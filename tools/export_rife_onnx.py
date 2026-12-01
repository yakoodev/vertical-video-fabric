"""Собрать ONNX плавного слоу из официальных весов RIFE v4.26 (Practical-RIFE, MIT).

Веса автора лежат на Hugging Face архивом PyTorch (https://huggingface.co/hzwer/RIFE, ``RIFEv4.26_0921.zip``,
внутри ``flownet.pkl``). Сервис крутит модель через onnxruntime (torch в образе нет), поэтому ONNX собирается один раз
на машине, где есть torch (любой 2.x, CPU хватает), и кладётся в ``<MEDIA_MODELS_DIR>/rife/rife_v4.26.onnx``
(docs/NOTICE-media.md).

Сеть ниже — архитектура IFNet из официального ``IFNet_HDv3.py`` (MIT, (c) 2021 hzwer), только для вывода: без
ветки обучения и с ``warp`` без кэша сетки (так её понимает экспорт ONNX). Веса грузятся ``weights_only=True`` —
из pickle не исполняется код.

    python -I tools/export_rife_onnx.py <flownet.pkl> <out.onnx>

Проверка: тот же вход через torch и через onnxruntime (если стоит) — расхождение печатается.
"""

from __future__ import annotations

import sys

import torch
import torch.nn as nn
import torch.nn.functional as F


def warp(inp: torch.Tensor, flow: torch.Tensor) -> torch.Tensor:
    _, _, h, w = inp.shape
    gx = torch.arange(w, dtype=inp.dtype, device=inp.device).view(1, 1, 1, w)
    gy = torch.arange(h, dtype=inp.dtype, device=inp.device).view(1, 1, h, 1)
    x = (gx + flow[:, 0:1]) * (2.0 / (w - 1.0)) - 1.0
    y = (gy + flow[:, 1:2]) * (2.0 / (h - 1.0)) - 1.0
    return F.grid_sample(inp, torch.cat([x, y], 1).permute(0, 2, 3, 1), mode="bilinear", padding_mode="border",
                         align_corners=True)


def conv(i: int, o: int, k: int = 3, s: int = 1, p: int = 1) -> nn.Sequential:
    return nn.Sequential(nn.Conv2d(i, o, k, s, p, bias=True), nn.LeakyReLU(0.2, True))


class Head(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.cnn0 = nn.Conv2d(3, 16, 3, 2, 1)
        self.cnn1 = nn.Conv2d(16, 16, 3, 1, 1)
        self.cnn2 = nn.Conv2d(16, 16, 3, 1, 1)
        self.cnn3 = nn.ConvTranspose2d(16, 4, 4, 2, 1)
        self.relu = nn.LeakyReLU(0.2, True)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = self.relu(self.cnn0(x))
        x = self.relu(self.cnn1(x))
        x = self.relu(self.cnn2(x))
        return self.cnn3(x)


class ResConv(nn.Module):
    def __init__(self, c: int) -> None:
        super().__init__()
        self.conv = nn.Conv2d(c, c, 3, 1, 1)
        self.beta = nn.Parameter(torch.ones((1, c, 1, 1)), requires_grad=True)
        self.relu = nn.LeakyReLU(0.2, True)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.relu(self.conv(x) * self.beta + x)


class IFBlock(nn.Module):
    def __init__(self, in_planes: int, c: int = 64) -> None:
        super().__init__()
        self.conv0 = nn.Sequential(conv(in_planes, c // 2, 3, 2, 1), conv(c // 2, c, 3, 2, 1))
        self.convblock = nn.Sequential(*[ResConv(c) for _ in range(8)])
        self.lastconv = nn.Sequential(nn.ConvTranspose2d(c, 4 * 13, 4, 2, 1), nn.PixelShuffle(2))

    def forward(self, x: torch.Tensor, flow: torch.Tensor | None = None, scale: float = 1):
        x = F.interpolate(x, scale_factor=1.0 / scale, mode="bilinear", align_corners=False)
        if flow is not None:
            flow = F.interpolate(flow, scale_factor=1.0 / scale, mode="bilinear", align_corners=False) * 1.0 / scale
            x = torch.cat((x, flow), 1)
        tmp = self.lastconv(self.convblock(self.conv0(x)))
        tmp = F.interpolate(tmp, scale_factor=scale, mode="bilinear", align_corners=False)
        return tmp[:, :4] * scale, tmp[:, 4:5], tmp[:, 5:]


class IFNet(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.block0 = IFBlock(7 + 8, c=192)
        self.block1 = IFBlock(8 + 4 + 8 + 8, c=128)
        self.block2 = IFBlock(8 + 4 + 8 + 8, c=96)
        self.block3 = IFBlock(8 + 4 + 8 + 8, c=64)
        self.block4 = IFBlock(8 + 4 + 8 + 8, c=32)
        self.encode = Head()

    def forward(self, img0: torch.Tensor, img1: torch.Tensor, timestep: torch.Tensor) -> torch.Tensor:
        """img0/img1 (1,3,H,W) 0..1, H и W кратны 128; timestep (1,1,1,1) → кадр (1,3,H,W)."""
        t = timestep.expand(-1, -1, img0.shape[2], img0.shape[3])
        f0, f1 = self.encode(img0), self.encode(img1)
        blocks = [self.block0, self.block1, self.block2, self.block3, self.block4]
        flow = mask = feat = None
        w0, w1 = img0, img1
        for block, scale in zip(blocks, (16, 8, 4, 2, 1)):  # scale_list Practical-RIFE при scale=1.0
            if flow is None:
                flow, mask, feat = block(torch.cat((img0, img1, f0, f1, t), 1), None, scale=scale)
            else:
                wf0, wf1 = warp(f0, flow[:, :2]), warp(f1, flow[:, 2:4])
                fd, mask, feat = block(torch.cat((w0, w1, wf0, wf1, t, mask, feat), 1), flow, scale=scale)
                flow = flow + fd
            w0, w1 = warp(img0, flow[:, :2]), warp(img1, flow[:, 2:4])
        m = torch.sigmoid(mask)
        return (w0 * m + w1 * (1 - m)).clamp(0, 1)


def main() -> None:
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    pkl, out = sys.argv[1], sys.argv[2]
    state = torch.load(pkl, map_location="cpu", weights_only=True)
    state = {k.replace("module.", ""): v for k, v in state.items()}
    net = IFNet().eval()
    missing, unexpected = net.load_state_dict(state, strict=False)
    if missing:
        sys.exit(f"в весах нет слоёв: {missing}")
    print("лишнее в весах (ветка обучения, на выводе не нужна):", sorted({k.split('.')[0] for k in unexpected}))
    a, b = torch.rand(1, 3, 256, 384), torch.rand(1, 3, 256, 384)
    ts = torch.full((1, 1, 1, 1), 0.5)
    with torch.no_grad():
        ref = net(a, b, ts)
    torch.onnx.export(net, (a, b, ts), out, input_names=["img0", "img1", "timestep"], output_names=["out"],
                      dynamic_axes={"img0": {2: "h", 3: "w"}, "img1": {2: "h", 3: "w"}, "out": {2: "h", 3: "w"}},
                      opset_version=17, dynamo=False)
    print("ONNX:", out)
    try:
        import onnxruntime as ort
    except ImportError:
        print("onnxruntime нет — сверка пропущена (проверь в окружении сервиса)")
        return
    sess = ort.InferenceSession(out, providers=["CPUExecutionProvider"])
    got = sess.run(None, {"img0": a.numpy(), "img1": b.numpy(), "timestep": ts.numpy()})[0]
    print(f"расхождение torch/onnx на шуме: {float(abs(got - ref.numpy()).max()):.4f}")


if __name__ == "__main__":
    main()
