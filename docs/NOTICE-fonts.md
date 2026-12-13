# Шрифты — лицензии (NOTICE)

Файл собирается из `app/font_catalog.json` командой `python tools/fetch_fonts.py <tmp> --notice`
(и заново при `--resolve`) — руками не править.

Все 59 семейств каталога распространяются по **SIL Open Font License 1.1** (OFL-1.1,
https://openfontlicense.org; текст — `vendor/fonts/OFL.txt`, он же кладётся рядом со шрифтами в образе).

Что это значит для сервиса:

- шрифты можно встраивать в приложение и распространять вместе с ним (образ Docker);
- готовые ролики, обложки и субтитры, нарисованные этими шрифтами, под OFL не попадают —
  указывать шрифт или автора в видео не нужно;
- продавать сами файлы шрифтов отдельно нельзя; изменённый шрифт с Reserved Font Name нельзя
  выпускать под тем же именем (мы такие не меняем, только переименовываем файлы).

Откуда файлы:

- **в репозитории** (`vendor/fonts`, отметка «комплект») — собраны `tools/build_fonts.py` из google/fonts,
  подробности о модификациях (разрезка вариативных на статику, прореживание CJK) — `vendor/fonts/LICENSES.md`;
- **каталог** — статические TTF Google Fonts без изменений, качаются при сборке образа
  (`tools/fetch_fonts.py`, ссылка с версией шрифта + sha256 в `app/font_catalog.json`); в образе рядом
  лежит `catalog-LICENSES.md` с копирайтами скачанного.

| Семейство | Категория | Откуда | Copyright | Источник |
|---|---|---|---|---|
| Montserrat | Гротески | комплект | Copyright 2024 The Montserrat.Git Project Authors (https://github.com/JulietaUla/Montserrat.git) | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/montserrat/Montserrat%5Bwght%5D.ttf |
| Rubik | Гротески | комплект | Copyright 2015 The Rubik Project Authors (https://github.com/googlefonts/rubik) | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/rubik/Rubik%5Bwght%5D.ttf |
| Unbounded | Акцидентные | комплект | Copyright 2022 The Unbounded Project Authors (https://github.com/googlefonts/unbounded) | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/unbounded/Unbounded%5Bwght%5D.ttf |
| Russo One | Акцидентные | комплект | Copyright (c) 2011-2012, Jovanny Lemonad (jovanny.ru), with Reserved Font Name "Russo" | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/russoone/RussoOne-Regular.ttf |
| Exo 2 | Акцидентные | комплект | Copyright 2013 The Exo 2 Project Authors (https://github.com/googlefonts/Exo-2.0) | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/exo2/Exo2%5Bwght%5D.ttf |
| Dela Gothic One | Мемы и «Impact» | комплект | Copyright 2020 The Dela Gothic Project Authors (https://github.com/syakuzen/DelaGothic) | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/delagothicone/DelaGothicOne-Regular.ttf |
| Rubik Mono One | Акцидентные | комплект | Copyright 2015 The Rubik Project Authors (mail@hubertfischer.com) | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/rubikmonoone/RubikMonoOne-Regular.ttf |
| Rubik Glitch | Акцидентные | комплект | Copyright 2020 The Rubik Filtered Project Authors (https://https://github.com/NaN-xyz/Rubik-Filtered) | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/rubikglitch/RubikGlitch-Regular.ttf |
| Oswald | Мемы и «Impact» | комплект | Copyright 2016 The Oswald Project Authors (https://github.com/googlefonts/OswaldFont) | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/oswald/Oswald%5Bwght%5D.ttf |
| Roboto Condensed | Узкие | комплект | Copyright 2011 The Roboto Project Authors (https://github.com/googlefonts/roboto-classic) | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/robotocondensed/RobotoCondensed%5Bwght%5D.ttf |
| PT Sans Narrow | Узкие | комплект | Copyright (c) 2010, ParaType Ltd. (http://www.paratype.com/public), with Reserved Font Names "PT Sans" and "ParaType". | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/ptsansnarrow/PT_Sans-Narrow-Web-Bold.ttf |
| Alumni Sans | Узкие | комплект | Copyright 2015 The Alumni Sans Project Authors (https://github.com/googlefonts/alumni) | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/alumnisans/AlumniSans%5Bwght%5D.ttf |
| Inter | Гротески | комплект | Copyright 2020 The Inter Project Authors (https://github.com/rsms/inter) | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/inter/Inter%5Bopsz%2Cwght%5D.ttf |
| Manrope | Гротески | комплект | Copyright 2018 The Manrope Project Authors (https://github.com/googlefonts/manrope) | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/manrope/Manrope%5Bwght%5D.ttf |
| Golos Text | Гротески | комплект | Copyright 2019 The Golos Text Project Authors (https://github.com/googlefonts/golos-text) | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/golostext/GolosText%5Bwght%5D.ttf |
| Nunito | Округлые | комплект | Copyright 2014 The Nunito Project Authors (https://github.com/googlefonts/nunito) | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/nunito/Nunito%5Bwght%5D.ttf |
| Caveat | Рукописные | комплект | Copyright 2014 The Caveat Project Authors (https://github.com/googlefonts/caveat) | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/caveat/Caveat%5Bwght%5D.ttf |
| Marck Script | Рукописные | комплект | Copyright (c) 2011, Denis Masharov <denis.masharov@gmail.com> & Marck Fogel, with Reserved Font Name "Marck Script". | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/marckscript/MarckScript-Regular.ttf |
| Comfortaa | Округлые | комплект | Copyright 2011 The Comfortaa Project Authors (https://github.com/alexeiva/comfortaa), with Reserved Font Name "Comfortaa". | https://raw.githubusercontent.com/alexeiva/comfortaa/4aa21cfb7b018629dcf17aab6220e638411c7164/fonts/TTF/Comfortaa-Bold.ttf |
| Lobster | Рукописные | комплект | Copyright 2010 The Lobster Project Authors (https://github.com/impallari/The-Lobster-Font), with Reserved Font Name "Lobster". | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/lobster/Lobster-Regular.ttf |
| Pacifico | Рукописные | комплект | Copyright 2018 The Pacifico Project Authors (https://github.com/googlefonts/Pacifico) | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/pacifico/Pacifico-Regular.ttf |
| Pangolin | Рукописные | комплект | Copyright 2016 The Pangolin Project Authors (https://github.com/googlefonts/pangolin) | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/pangolin/Pangolin-Regular.ttf |
| Press Start 2P | Пиксельные | комплект | Copyright 2012 The Press Start 2P Project Authors (cody@zone38.net), with Reserved Font Name "Press Start 2P". | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/pressstart2p/PressStart2P-Regular.ttf |
| PT Serif | С засечками | комплект | Copyright (c) 2010, ParaType Ltd. (http://www.paratype.com/public), with Reserved Font Names "PT Sans", "PT Serif" and "ParaType". | https://raw.githubusercontent.com/google/fonts/47d54ca1ebb14fd864695f1d39dc734f39017c33/ofl/ptserif/PT_Serif-Web-Bold.ttf |
| Sofia Sans Extra Condensed | Мемы и «Impact» | каталог | Copyright 2019 The Sofia Sans Project Authors (https://github.com/lettersoup/Sofia-Sans) | https://fonts.google.com/specimen/Sofia+Sans+Extra+Condensed |
| Days One | Акцидентные | каталог | Copyright (c) 2011, Jovanny Lemonad (http://www.jovanny.ru) with Reserved Font Name "Days One" | https://fonts.google.com/specimen/Days+One |
| Rubik Spray Paint | Акцидентные | каталог | Copyright 2020 The Rubik Filtered Project Authors (https://https://github.com/NaN-xyz/Rubik-Filtered) | https://fonts.google.com/specimen/Rubik+Spray+Paint |
| Oi | Мемы и «Impact» | каталог | Copyright 2019 The Oi! Project Authors (https://github.com/kosbarts/Oi) | https://fonts.google.com/specimen/Oi |
| Seymour One | Акцидентные | каталог | Copyright 2011 The Seymour One Project Authors (https://github.com/googlefonts/seymourFont) | https://fonts.google.com/specimen/Seymour+One |
| Ruslan Display | Акцидентные | каталог | Copyright 2011 Oleg Snarsky, Denis Masharov, Vladimir Rabdu, with Reserved Font Name 'Ruslan', 'Ruslan Display'. | https://fonts.google.com/specimen/Ruslan+Display |
| Rubik Bubbles | Акцидентные | каталог | Copyright 2020 The Rubik Filtered Project Authors (https://https://github.com/NaN-xyz/Rubik-Filtered) | https://fonts.google.com/specimen/Rubik+Bubbles |
| Rubik Wet Paint | Акцидентные | каталог | Copyright 2020 The Rubik Filtered Project Authors (https://https://github.com/NaN-xyz/Rubik-Filtered) | https://fonts.google.com/specimen/Rubik+Wet+Paint |
| Underdog | Акцидентные | каталог | Copyright (c) 2012, Sergey Steblina (sergey@steblina.com), Jovanny Lemonad (lemonad@jovanny.ru), with Reserved Font Name 'Underdog' | https://fonts.google.com/specimen/Underdog |
| Montserrat Alternates | Акцидентные | каталог | Copyright 2011 The Montserrat Project Authors (https://github.com/JulietaUla/Montserrat) | https://fonts.google.com/specimen/Montserrat+Alternates |
| Jura | Акцидентные | каталог | Copyright 2019 The Jura Project Authors (https://github.com/ossobuffo/jura) | https://fonts.google.com/specimen/Jura |
| Tektur | Акцидентные | каталог | Copyright 2023 The Tektur Project Authors (https://www.github.com/hyvyys/Tektur) | https://fonts.google.com/specimen/Tektur |
| Onest | Гротески | каталог | Copyright 2021 The Onest Project Authors (https://github.com/googlefonts/onest) | https://fonts.google.com/specimen/Onest |
| Jost | Гротески | каталог | Copyright 2020 The Jost Project Authors (https://github.com/indestructible-type) | https://fonts.google.com/specimen/Jost |
| Yanone Kaffeesatz | Узкие | каталог | Copyright 2010 The Yanone Kaffeesatz Project Authors (https://github.com/yanone/kaffeesatz) | https://fonts.google.com/specimen/Yanone+Kaffeesatz |
| Fira Sans Extra Condensed | Узкие | каталог | Copyright (c) 2012-2015, The Mozilla Foundation and Telefonica S.A. | https://fonts.google.com/specimen/Fira+Sans+Extra+Condensed |
| Balsamiq Sans | Округлые | каталог | Copyright 2011 The Balsamiq Sans Project Authors (https://github.com/balsamiq/balsamiqsans) | https://fonts.google.com/specimen/Balsamiq+Sans |
| Playfair Display | С засечками | каталог | Copyright 2017 The Playfair Display Project Authors (https://github.com/clauseggers/Playfair-Display), with Reserved Font Name "Playfair Display" | https://fonts.google.com/specimen/Playfair+Display |
| Cormorant Garamond | С засечками | каталог | Copyright 2015 the Cormorant Project Authors (github.com/CatharsisFonts/Cormorant) | https://fonts.google.com/specimen/Cormorant+Garamond |
| EB Garamond | С засечками | каталог | Copyright 2017 The EB Garamond Project Authors (https://github.com/octaviopardo/EBGaramond12) | https://fonts.google.com/specimen/EB+Garamond |
| Lora | С засечками | каталог | Copyright 2011 The Lora Project Authors (https://github.com/cyrealtype/Lora-Cyrillic), with Reserved Font Name "Lora". | https://fonts.google.com/specimen/Lora |
| Forum | С засечками | каталог | Copyright (c) 2011, Denis Masharov <denis.masharov@gmail.com>, with Reserved Font Name "Forum". | https://fonts.google.com/specimen/Forum |
| Prata | С засечками | каталог | Copyright 2011 The Prata Project Authors (https://github.com/cyrealtype/Prata) | https://fonts.google.com/specimen/Prata |
| Yeseva One | С засечками | каталог | Copyright 2012 The Yeseva One Project Authors (lemonad@jovanny.ru), with Reserved Font Name "Yeseva". | https://fonts.google.com/specimen/Yeseva+One |
| Bitter | С засечками | каталог | Copyright 2011 The Bitter Project Authors (https://github.com/solmatas/BitterPro) with Reserved Font Name "Bitter Pro". | https://fonts.google.com/specimen/Bitter |
| Bad Script | Рукописные | каталог | Copyright 2011 The Bad Script Project Authors (https://github.com/alexeiva/badscript) | https://fonts.google.com/specimen/Bad+Script |
| Neucha | Рукописные | каталог | Copyright (c) 2008-2010 by Jovanny Lemonad (http://www.jovanny.ru) | https://fonts.google.com/specimen/Neucha |
| Amatic SC | Рукописные | каталог | Copyright 2015 The Amatic SC Project Authors (https://github.com/googlefonts/AmaticSC) | https://fonts.google.com/specimen/Amatic+SC |
| Shantell Sans | Рукописные | каталог | Copyright 2022 The Shantell Sans Project Authors (https://github.com/arrowtype/shantell-sans) | https://fonts.google.com/specimen/Shantell+Sans |
| Great Vibes | Рукописные | каталог | Copyright 2015 The Great Vibes Pro Project Authors (https://github.com/googlefonts/great-vibes) | https://fonts.google.com/specimen/Great+Vibes |
| Tiny5 | Пиксельные | каталог | Copyright 2022-2024 The Tiny5 Project Authors (https://github.com/Gissio/font_tiny5) | https://fonts.google.com/specimen/Tiny5 |
| Handjet | Пиксельные | каталог | Copyright 2018 The Handjet Project Authors (https://github.com/rosettatype/Handjet/) | https://fonts.google.com/specimen/Handjet |
| JetBrains Mono | Моноширинные | каталог | Copyright 2020 The JetBrains Mono Project Authors (https://github.com/JetBrains/JetBrainsMono) | https://fonts.google.com/specimen/JetBrains+Mono |
| IBM Plex Mono | Моноширинные | каталог | Copyright © 2017 IBM Corp. with Reserved Font Name "Plex" | https://fonts.google.com/specimen/IBM+Plex+Mono |
| PT Mono | Моноширинные | каталог | Copyright (c) 2011, ParaType Ltd. (http://www.paratype.com/public), with Reserved Font Names "PT Sans", "PT Serif", "PT Mono" and "ParaType". | https://fonts.google.com/specimen/PT+Mono |
