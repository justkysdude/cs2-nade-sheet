CS2 Nade Sheet для Windows
==========================

Что это
-------
Оверлей-шпаргалка по раскидкам гранат CS2 (1267 раскидок, 13 карт, фото,
поиск, избранное, свои раскидки) + CS2 Nade Sheet Studio — конструктор биндов,
оформления, своих раскидок и обновлений. Оверлей прозрачен для кликов в обычном
режиме, не забирает фокус у игры и не изменяет файлы CS2/Steam.

Вариант 1. Готовый архив с .exe (ничего ставить не нужно)
---------------------------------------------------------
1) Скачай со страницы Releases на GitHub архив
   CS2NadeSheet-<версия>-windows-x86_64-exe.zip и распакуй его целиком
   (например, в C:\Games\CS2NadeSheet). Внутри уже лежат:
     CS2NadeSheetStudio.exe   — Студия (конструктор, откроется в браузере)
     CS2NadeSheetOverlay.exe  — оверлей поверх игры
     data\lineups.json, data\img\, VERSION, studio.html, README-WINDOWS.txt
2) Запусти CS2NadeSheetStudio.exe — откроется браузер с локальной страницей
   Studio (адрес 127.0.0.1 и токен сессии печатаются в консоли; сервер слушает
   только localhost). Во вкладке «Бинды» при желании поменяй горячие клавиши,
   во вкладке «Оформление» — цвета/раскладку/масштаб.
3) Запусти CS2NadeSheetOverlay.exe — панель появится справа поверх игры.
   Запускай оверлей после CS2 или до неё — он рисуется поверх всех окон.
4) Ярлыки в меню «Пуск» и на рабочем столе:
     powershell -ExecutionPolicy Bypass -File packaging\windows\install-shortcuts.ps1
   (в exe-сборке скрипт сам выберет .exe; автозагрузка оверлея — скопируй ярлык
   Overlay в папку автозагрузки: Win+R -> shell:startup).

Важно про .exe-сборку:
- Это portable-сборка: все данные (config.json, favorites.json,
  custom_lineups.json, свои картинки data\img\custom_*) создаются рядом с .exe
  в папке data\. Храни папку целиком, чтобы не потерять настройки.
- Автоустановка обновлений из Студии в .exe-режиме отключена (новый Python-код
  из архива не заменит старый код внутри exe). Проверять обновления можно, а
  для перехода на новую версию скачай новый архив релиза и замени всё, кроме
  своих data\config.json, data\favorites.json, data\custom_lineups.json и
  data\img\custom_*.
- .exe собраны PyInstaller (--onefile --windowed), без установки Python.
  При первом запуске Windows SmartScreen может спросить подтверждение —
  «Подробнее» -> «Выполнить в любом случае» (архив без цифровой подписи
  сертификатом Microsoft).

Вариант 2. Запуск из исходников (Python)
----------------------------------------
1) Установи Python 3.10+ с python.org: галочка «Add python.exe to PATH»,
   опции tcl/tk и pip оставь включёнными.
2) В командной строке выполни:
     py -3 -m pip install pillow cryptography
3) Запусти NadeSheet.bat (или packaging\windows\NadeSheet.bat) — откроется
   Studio в браузере. Оверлей запускается OverlayWindows.bat (или
   packaging\windows\OverlayWindows.bat). Они читают те же data\config.json,
   data\lineups.json, data\favorites.json, data\custom_lineups.json.
   BAT-файлы сами выберут .exe, если он лежит рядом.
4) Ярлыки и автозагрузка — так же, как в варианте 1.

Горячие клавиши по умолчанию
----------------------------
Win+F1        показать/скрыть оверлей        Win+F9   фото вкл/выкл
Win+F2/F3     следующая/предыдущая карта     Win+F10  режим мыши
Win+F4        следующий тип                  Win+F11  поиск
Win+Shift+F4  предыдущий тип                 Win+F12  только избранное
Win+F5/F6     страница назад/вперёд          Win+Shift+F1  помощь «?»
Win+F7        сторона                        Win+Shift+F2  открыть Studio
Win+F8        перечитать базу/настройки
Все бинды меняются в Studio -> Бинды и хранятся в data\config.json; оверлей
читает их при старте и по команде reload (Win+F8). Кнопка «?» в правом верхнем
углу оверлея показывает актуальные бинды и кнопку открытия Студии.

Как устроен оверлей
-------------------
- Прозрачное layered-окно (WS_EX_LAYERED + WS_EX_TRANSPARENT + WS_EX_TOOLWINDOW +
  WS_EX_NOACTIVATE) + tkinter-отрисовка; не забирает фокус у игры.
- Глобальные хоткеи через WH_KEYBOARD_LL (Win+F1..F12, Win+Shift+F1/F2);
  бинды читаются из data\config.json.
- В обычном режиме кликабельны только кнопки (чипы, звёздочки, поиск, «?»);
  режим мыши (Win+F10) включает панель целиком, колесо листает страницы.
- На время ввода поиска оверлей получает клавиатуру, Enter/Esc возвращают
  фокус игре.
- Studio и оверлей общаются по localhost TCP (127.0.0.1, случайный порт в
  %TEMP%\cs2-nade-sheet.port; файл создаётся только на время работы оверлея).

Необязательно: пересобрать .exe самому
--------------------------------------
Из корня репозитория (нужен Python 3.10+ для Windows и интернет для pip):
     powershell -ExecutionPolicy Bypass -File packaging\windows\build-exe.ps1
Результат:
     dist\CS2NadeSheet\CS2NadeSheetStudio.exe
     dist\CS2NadeSheet\CS2NadeSheetOverlay.exe
     dist\CS2NadeSheet\data\lineups.json, data\img\..., VERSION, studio.html
     dist\CS2NadeSheet-<версия>-windows-x86_64-exe.zip
То же самое автоматически собирает GitHub Actions при пуше в main и при
создании релиза (см. .github\workflows\).

Обновления из исходников (Python)
----------------------------------
Studio -> Обновления: укажи URL манифеста (например,
https://github.com/<владелец>/<репозиторий>/releases/latest/download/update-manifest.json)
и публичный ключ Ed25519 из файла nade_sheet_public_key.txt, нажми «Проверить
обновления», затем «Установить обновление». Архив скачивается для
windows-x86_64, проверяются SHA-256 и подпись, перед заменой создаётся
резервная копия, пользовательские data\config.json, favorites.json,
custom_lineups.json и свои картинки сохраняются. После установки Студия
перезапускается; оверлей перезапусти вручную (OverlayWindows.bat или ярлык).
Откат — кнопка «Откатить» у резервной копии. В .exe-сборке автоустановка
отключена (см. выше).

Проверка и ограничения
----------------------
Сборка .exe и запуск проверены в Linux-окружении через portable Wine 12 с
Windows Python 3.12.16 (headless Wayland/Sway): Studio .exe отвечает на /api/ping
и /api/state, сохраняет настройки; оверлей .exe создаёт окно, отвечает на
команды (toggle/help/карта/тип/мышь), получает reload от Studio, рисует
панель и помощь. На реальной Windows 10/11 с CS2 запуск не выполнялся:
глобальные хоткеи WH_KEYBOARD_LL, click-through поверх полноэкранной CS2 и
поведение шрифтов tkinter нужно проверить на живой системе. Если что-то в
отрисовке/шрифтах будет выглядеть не так — сообщи, поправим.
