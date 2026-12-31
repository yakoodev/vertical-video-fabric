//! tinyasr-cli: звук 16 кГц моно → JSON со словами. Обёртка над библиотекой tinyasr для app/tiny_asr.py.
//!
//! `tinyasr-cli --model M.tzf --vad silero_vad.onnx [--lang ru] [--threads 4] [--beam 4] [--hint ФРАЗА]... ЗВУК`
//!
//! ЗВУК — wav (PCM s16le, 1 канал, 16000 Гц) или `-`: сырой s16le со stdin. Ответ — одна строка JSON в stdout:
//! `{"lang":"ru","duration":12.3,"load_sec":0.13,"decode_sec":0.2,"words":[{"word":"Привет,","start":0.5,"end":0.9}]}`.
//! Ошибка — текст в stderr и код 1 (2 — неверные аргументы). Файлов, кроме трёх названных, не открывает, ничего не
//! пишет, в сеть не ходит.

use std::io::{self, Read, Seek, SeekFrom, Write};
use std::time::Instant;

const RATE: usize = 16_000;
/// Звук подаётся такими кусками: час записи не лежит в памяти целиком.
const CHUNK_SAMPLES: usize = RATE * 10;
const USAGE: &str = "tinyasr-cli --model M.tzf --vad V.onnx [--lang ru] [--threads N] [--beam N] [--hint TEXT]... FILE.wav|-";

struct Args {
    model: String,
    vad: String,
    lang: String,
    threads: usize,
    beam: usize,
    hints: Vec<String>,
    input: String,
}

fn parse_args(mut it: impl Iterator<Item = String>) -> Result<Args, String> {
    let mut a = Args { model: String::new(), vad: String::new(), lang: "ru".into(), threads: 1, beam: tinyasr::DEFAULT_BEAM, hints: Vec::new(), input: String::new() };
    while let Some(key) = it.next() {
        let mut value = || it.next().ok_or_else(|| format!("{key}: value is missing"));
        match key.as_str() {
            "--model" => a.model = value()?,
            "--vad" => a.vad = value()?,
            "--lang" => a.lang = value()?,
            "--threads" => a.threads = value()?.parse().map_err(|_| "--threads: not a number")?,
            "--beam" => a.beam = value()?.parse().map_err(|_| "--beam: not a number")?,
            "--hint" => a.hints.push(value()?),
            k if k.starts_with("--") => return Err(format!("unknown option {k}")),
            _ if a.input.is_empty() => a.input = key,
            _ => return Err("more than one input".into()),
        }
    }
    if a.model.is_empty() || a.vad.is_empty() || a.input.is_empty() {
        return Err("--model, --vad and an input are required".into());
    }
    a.threads = a.threads.clamp(1, 64);
    a.beam = a.beam.clamp(1, 16);
    Ok(a)
}

/// Встать на начало сэмплов wav; вернуть длину данных в байтах (у потокового wav она бывает 0 или u32::MAX — до конца).
fn wav_data(f: &mut (impl Read + Seek)) -> Result<u64, String> {
    let bad = |e: io::Error| format!("wav: {e}");
    let mut head = [0u8; 12];
    f.read_exact(&mut head).map_err(bad)?;
    if &head[..4] != b"RIFF" || &head[8..] != b"WAVE" {
        return Err("not a wav file".into());
    }
    let mut format_ok = false;
    loop {
        let mut h = [0u8; 8];
        f.read_exact(&mut h).map_err(|_| "wav: no data chunk")?;
        let size = u32::from_le_bytes([h[4], h[5], h[6], h[7]]);
        match &h[..4] {
            b"data" if !format_ok => return Err("wav: need PCM s16le, mono, 16000 Hz".into()),
            b"data" => return Ok(if size == 0 || size == u32::MAX { u64::MAX } else { size as u64 }),
            b"fmt " if size >= 16 => {
                let mut b = [0u8; 16];
                f.read_exact(&mut b).map_err(bad)?;
                let u16_at = |i: usize| u16::from_le_bytes([b[i], b[i + 1]]);
                // 0xFFFE — WAVE_FORMAT_EXTENSIBLE: тот же PCM, вид — по числу бит
                format_ok = matches!(u16_at(0), 1 | 0xFFFE) && u16_at(2) == 1 && u32::from_le_bytes([b[4], b[5], b[6], b[7]]) == RATE as u32 && u16_at(14) == 16;
                f.seek(SeekFrom::Current((size - 16 + (size & 1)) as i64)).map_err(bad)?;
            }
            _ => {
                f.seek(SeekFrom::Current(size as i64 + (size & 1) as i64)).map_err(bad)?;
            }
        }
    }
}

/// Следующие до `CHUNK_SAMPLES` сэмплов; пусто — звук кончился.
fn read_pcm(r: &mut impl Read, buf: &mut Vec<u8>) -> io::Result<Vec<f32>> {
    buf.clear();
    r.take(CHUNK_SAMPLES as u64 * 2).read_to_end(buf)?;
    Ok(buf.chunks_exact(2).map(|b| i16::from_le_bytes([b[0], b[1]]) as f32 / 32768.0).collect())
}

fn json_str(s: &str) -> String {
    let mut o = String::with_capacity(s.len() + 2);
    o.push('"');
    for c in s.chars() {
        match c {
            '"' => o.push_str("\\\""),
            '\\' => o.push_str("\\\\"),
            c if (c as u32) < 0x20 => o.push_str(&format!("\\u{:04x}", c as u32)),
            c => o.push(c),
        }
    }
    o.push('"');
    o
}

fn run(a: Args) -> Result<String, String> {
    let t = Instant::now();
    let mut models = tinyasr::Models::load_file(&a.model, &a.vad)?;
    models.set_threads(a.threads);
    let load = t.elapsed().as_secs_f64();

    let mut input: Box<dyn Read> = if a.input == "-" {
        Box::new(io::stdin().lock())
    } else {
        let mut f = io::BufReader::new(std::fs::File::open(&a.input).map_err(|e| format!("input: {e}"))?);
        let len = wav_data(&mut f)?;
        Box::new(f.take(len))
    };

    let t = Instant::now();
    let mut rec = tinyasr::Transcription::new(&models, &a.lang, a.beam)?;
    if !a.hints.is_empty() {
        let hints: Vec<&str> = a.hints.iter().map(String::as_str).collect();
        rec.set_context_phrases(&hints, 0.0); // 0 — вес библиотеки по умолчанию
    }
    let (mut words, mut buf) = (Vec::new(), Vec::new());
    loop {
        let pcm = read_pcm(&mut input, &mut buf).map_err(|e| format!("input: {e}"))?;
        if pcm.is_empty() {
            break;
        }
        rec.push(&pcm);
        while let Some(piece) = rec.next() {
            words.extend(piece);
        }
    }
    rec.finish();
    let duration = rec.duration();
    while let Some(piece) = rec.next() {
        words.extend(piece);
    }
    let words: Vec<String> = words
        .iter()
        .filter(|w| !w.text.trim().is_empty())
        .map(|w| format!("{{\"word\":{},\"start\":{:.3},\"end\":{:.3}}}", json_str(w.text.trim()), w.start, w.end))
        .collect();
    Ok(format!(
        "{{\"lang\":{},\"duration\":{duration:.3},\"load_sec\":{load:.3},\"decode_sec\":{:.3},\"words\":[{}]}}\n",
        json_str(&a.lang),
        t.elapsed().as_secs_f64(),
        words.join(",")
    ))
}

fn main() {
    let args = parse_args(std::env::args().skip(1)).unwrap_or_else(|e| {
        eprintln!("{e}\nusage: {USAGE}");
        std::process::exit(2)
    });
    let out = run(args).and_then(|json| io::stdout().lock().write_all(json.as_bytes()).map_err(|e| format!("stdout: {e}")));
    if let Err(e) = out {
        eprintln!("{e}");
        std::process::exit(1);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn wav(channels: u16, rate: u32, extra: &[u8], pcm: &[i16]) -> Vec<u8> {
        let mut v = b"RIFF\0\0\0\0WAVEfmt \x10\0\0\0\x01\0".to_vec();
        v.extend(channels.to_le_bytes());
        v.extend(rate.to_le_bytes());
        v.extend([0, 0, 0, 0, 2, 0, 16, 0]);
        v.extend(extra);
        v.extend(b"data");
        v.extend((pcm.len() as u32 * 2).to_le_bytes());
        v.extend(pcm.iter().flat_map(|s| s.to_le_bytes()));
        v
    }

    #[test]
    fn wav_header() {
        // ffmpeg пишет перед data кусок LIST; нечётная длина куска дополняется байтом
        let mut f = io::Cursor::new(wav(1, 16000, b"LIST\x03\0\0\0abc\0", &[1, -32768]));
        assert_eq!(wav_data(&mut f), Ok(4));
        assert_eq!(read_pcm(&mut f, &mut Vec::new()).unwrap(), vec![1.0 / 32768.0, -1.0]);
        assert!(wav_data(&mut io::Cursor::new(wav(2, 16000, b"", &[]))).is_err());
        assert!(wav_data(&mut io::Cursor::new(wav(1, 44100, b"", &[]))).is_err());
        assert!(wav_data(&mut io::Cursor::new(b"not a wav file at all".to_vec())).is_err());
    }

    #[test]
    fn json_and_args() {
        assert_eq!(json_str("а\"\\\n"), "\"а\\\"\\\\\\u000a\"");
        let parse = |s: &str| parse_args(s.split(' ').map(String::from));
        let a = parse("--model m --vad v --hint один --hint два --threads 2 x.wav").unwrap();
        assert_eq!((a.lang.as_str(), a.threads, a.hints.len(), a.input.as_str()), ("ru", 2, 2, "x.wav"));
        assert!(parse("--model m x.wav").is_err());
        assert!(parse("--model m --vad v --wat x.wav").is_err());
    }
}
