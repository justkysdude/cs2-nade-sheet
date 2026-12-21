# CS2 Nade Sheet — оверлей-шпаргалка по раскидкам гранат

Прозрачный **click-through** оверлей для Counter-Strike 2 на CachyOS / Sway (Wayland)
и отдельное приложение-конструктор **CS2 Nade Sheet Studio** для Linux и Windows.
Панель висит справа поверх полноэкранной игры, не забирает фокус и не перехватывает
мышь/клавиатуру. Есть поиск по словам, избранные раскидки по картам, фильтры,
управление мышью, кнопка **`?`** со всеми биндами, свои раскидки с картинками,
смена любых горячих клавиш, тема/раскладка и **удалённые обновления кода и
приложения** по подписанному манифесту. Файлы игры не изменяются.

> Версия 2.0.1. В Windows-оверлее (`overlay_win.py`) учтены жалобы на
> некорректную работу: корректное масштабирование на мониторах 125–200 %
> (DPI-awareness), клики по кнопкам/звёздам/поиску работают в обычном режиме
> без включения «режима мыши», «Пуск» больше не открывается после `Win+F1…F12`
> (key-up Win проглатывается), надёжный фокус в поле поиска, 64-бит-безопасные
> Win32-прототипы, сохранение выбранной карты/фильтров/страницы при перезагрузке,
> LRU-кэш картинок и лог ошибок `data/overlay-error.log` (у `.exe` нет консоли).
> Исправлен запуск Studio из-под `pythonw`/`.exe` без консоли (раньше `print`
> мог падать при `stdout=None`), порт Studio на Windows больше не делится между
> двумя экземплярами. Windows-часть проверена в Linux-окружении под portable
> Wine 12 с Windows Python 3.12 (headless Wayland), плюс headless-тесты логики;
> на реальной Windows 10/11 с CS2 ещё не запускалась — см. раздел «Windows».

**Где скачать:** релизы (zip для Linux/Windows и готовый Windows `.exe`-пакет)
публикуются на странице **Releases** репозитория на GitHub. Пошаговая инструкция
по созданию репозитория, публикации релиза, настройке подписи и
обновлению кода — в [`PUBLISHING.md`](PUBLISHING.md).

## Что показывает

- **1267 раскидок** по **13 картам**: Ancient, Anubis, Cache, Cobblestone, Dust II,
  Inferno, Italy, Mirage, Nuke, Office, Overpass, Train, Vertigo.
- **791 официальная раскидка** csnades.gg (из них 786 с `setpos`/`setang` и
  **фото-подсказкой**): карточка содержит сплит-кадр
  **«КУДА ПАДАЕТ» (слева) / «ОТКУДА КИДАТЬ» (справа)** — вид от точки броска с
  прицелом, а также заголовок «Откуда → Куда», технику броска, движение,
  точность, время в воздухе, консольные координаты и (если есть) описание.
- **476 community-раскидок** csnades.gg (добавлены вручную игроками): у большинства
  (467) есть превью YouTube-ролика, описание и ссылка `youtu.be/...`. У 9 роликов
  превью недоступно — показывается только текст.
- **Office (2)** и **Italy (10)** есть только в community-базе: оверлей явно
  помечает такие карточки бейджем
  **`COMMUNITY · БЕЗ SETPOS · НЕ ПРОВЕРЕНО В ИГРЕ`**. Их стоит перепроверять в игре.
- В соревновательном режиме `setpos`/`setang` недоступны — ориентируйтесь на
  картинку-подсказку (куда встать и куда целиться) и описание, а не на координаты.

## Скачать готовое

- **Windows 10/11 (без установки Python):** на странице Releases скачай
  `CS2NadeSheet-<версия>-windows-x86_64-exe.zip`, распакуй целиком и запусти
  `CS2NadeSheetStudio.exe` (конструктор) или `CS2NadeSheetOverlay.exe` (оверлей).
  Подробности — в `README-WINDOWS.txt` внутри архива и в разделе «Windows».
- **Windows (из исходников):** `cs2-nade-sheet-windows-x86_64-<версия>.zip`
  (нужен Python 3.10+, `pip install pillow cryptography`) либо `Code → Download ZIP`.
- **Linux:** `cs2-nade-sheet-linux-x86_64-<версия>.zip` (или `git clone`);
  Studio — `./cs2-nade-sheet`, оверлей — `./run.sh`.
- **Автообновление:** Studio → Обновления → URL манифеста
  `https://github.com/<владелец>/<репозиторий>/releases/latest/download/update-manifest.json`
  и публичный ключ Ed25519 из `nade_sheet_public_key.txt`. В portable
  `.exe`-сборке автоустановка отключена (новый код не заменит код внутри exe):
  новая версия ставится заменой папки `CS2NadeSheet` из свежего релиза с
  сохранением `data/config.json`, `data/favorites.json`,
  `data/custom_lineups.json` и `data/img/custom_*`.

## Запуск

```bash
~/cs2-nade-sheet/run.sh           # status (по умолчанию)
~/cs2-nade-sheet/run.sh start     # запустить (видимым)
~/cs2-nade-sheet/run.sh start --hidden   # запустить скрытым
~/cs2-nade-sheet/run.sh stop     # остановить
~/cs2-nade-sheet/run.sh toggle   # показать/скрыть (или запустить, если не запущен)
```

После установки биндов (см. ниже) оверлей запускается автоматически при первом
нажатии любой из клавиш `Super+F1…F12`. `Super+F1` показывает/скрывает панель.
При старте без `--hidden` панель сразу видна. Конструктор и обновления:

```bash
~/cs2-nade-sheet/run.sh studio          # или ./cs2-nade-sheet, или кнопка «Открыть Студию» в «?»
```

## Горячие клавиши

Значения по умолчанию (все меняются в Studio → **Бинды**; актуальные всегда
показывает кнопка **`?`** в правом верхнем углу оверлея):

| Клавиши | Действие |
|---|---|
| `Super+F1` | показать / скрыть оверлей |
| `Super+F2` / `Super+F3` | следующая / предыдущая карта |
| `Super+F4` / `Super+Shift+F4` | следующий / предыдущий тип (Все → Дым → Флеш → Молотов → ХЕ) |
| `Super+F5` / `Super+F6` | предыдущая / следующая страница |
| `Super+F7` | сторона: Все → T → CT |
| `Super+F8` | перечитать `data/config.json`, `data/lineups.json`, свои раскидки и картинки (reload) |
| `Super+F9` | показать / скрыть фото-подсказки (текстовый компактный режим) |
| `Super+F10` | переключить режим мыши: вкл — вся панель ловит мышь и колесо, выкл — только кнопки |
| `Super+F11` | поиск по словам: открыть поле ввода / выйти из него (запрос остаётся) |
| `Super+F12` | фильтр «только избранные» на текущей карте |
| `Super+Shift+F1` | открыть / закрыть панель «?» со всеми биндами и подсказками |
| `Super+Shift+F2` | открыть CS2 Nade Sheet Studio (конструктор) |

### Кнопка «?» — все бинды в оверлее

В правом верхнем углу шапки есть кнопка **`?`** (клик мышью или `Super+Shift+F1`).
Она открывает панель помощи: две колонки со **всеми** действиями оверлея и их
текущими (в том числе переназначенными) клавишами, краткие подсказки по мыши,
поиску и избранному, кнопки **`× Закрыть`** и **`Открыть Студию`**. Помощь
закрывается повторным `?`, `Esc`-командой, сменой карты/страницы/поиском или
скрытием оверлея. Подсказки у кнопок и в подвале тоже подставляют актуальные
бинды.

### Поиск по словам

Поле поиска — в шапке панели (справа от подзаголовка). Ввести запрос можно
кликом по полю или `Super+F11`; далее печатать с клавиатуры:

- ищет по названию («Откуда → Куда»), описанию, slug, автору, типу/стороне
  и подписям (включая русские: `дым`, `флеш`, `молотов`, `хе`, `террор`,
  `спецназ` и т.п.);
- несколько слов через пробел — все должны встретиться (например,
  `ramp jungle`, `a site smoke`);
- регистр и `ё/е` не важны, работает и кириллица, и латиница;
- поиск комбинируется с выбранной картой, типом, стороной и фильтром избранного;
- `Backspace` — стереть символ, `Ctrl+U` или кнопка `×` — очистить всё;
- `Enter` или `Esc` — выйти из ввода и вернуть клавиатуру игре (запрос остаётся,
  результаты — на экране); `Super+F11` или клик по другому элементу панели тоже
  выходят из ввода.

Пока поле ввода активно, слой временно получает `keyboard_mode=EXCLUSIVE`, а
после `Enter`/`Esc`/скрытия панели возвращается `keyboard_mode=NONE` — клавиши
снова уходят в CS2. В подвале в это время подсказка «Enter — ок · Esc — выйти».

### Избранные раскидки по картам

- На каждой карточке справа вверху есть звёздочка **`☆` / `★`** — клик добавляет
  раскидку в избранное текущей карты или убирает из него.
- Избранное хранится **отдельно для каждой карты** в `data/favorites.json`
  (`{ "mirage": ["id", ...], ... }`) и переживает перезапуск оверлея.
- В строке **СТОРОНА** есть чип **`★ Избранное N`** — клик или `Super+F12`
  показывает только избранные раскидки выбранной карты (повторный клик — все).
  Чип работает вместе с фильтрами типа/стороны и поиском.
- Если на карте ещё нет избранных, показывается подсказка нажать `☆` на карточке.

### Управление мышью и подсказки по кнопкам

Когда панель видна, по ней можно кликать мышью:

- чипы **КАРТА**, **ТИП**, **СТОРОНА** — выбор фильтра (как `Super+F2/F3`, `F4`, `F7`);
- чип **`★ Избранное N`** — только избранные на этой карте (как `Super+F12`);
- звёздочки **`☆/★`** на карточках — добавить/убрать из избранного;
- поле **«Поиск по словам…»** и **`×`** — ввод запроса и очистка;
- кнопки в подвале: **`‹ Стр.`** / **`Стр. ›`** — листать страницы,
  **`Фото: вкл/выкл`** — скрыть/показать фото-подсказки,
  **`Мышь: вкл/выкл`** — режим мыши, **`Обновить`** — reload,
  **`Скрыть`** — спрятать панель (вернуть — `Super+F1`).

При наведении на любую кнопку или чип она подсвечивается, курсор становится
указателем, а над (или под) ней всплывает подсказка: что делает ЛКМ и какая
горячая клавиша за это отвечает.

**Обычный режим (мышь: выкл, по умолчанию).** Кликабельны только сами кнопки:
input region окна = объединение их прямоугольников, вся остальная площадь
панели остаётся click-through, клавиатурный фокус не забирается
(`keyboard_mode=NONE`), мышь и клавиатура работают в игре.

**Режим мыши (мышь: вкл).** Включается кнопкой **`Мышь: вкл`** в подвале,
клавишей **`Super+F10`** или `./nade_sheet_ctl toggle-mouse`. В этом режиме
input region расширяется на всю панель: клики и колесо мыши над ней не уходят
в игру, а колесо листает страницы вверх/вниз; клики по пустым местам ничего не
делают. Кнопка режима обводится акцентом, а в подвале слева видна подсказка
«Мышь вкл: колесо — стр. · Super+F10 — выкл». Выключить можно той же кнопкой
`Мышь: вкл`, `Super+F10` или `./nade_sheet_ctl set-mouse off`; после выключения
панель снова становится click-through везде, кроме кнопок, фокус остаётся на
CS2. `Super+F1` по-прежнему показывает/скрывает панель в любом режиме.
Звёздочки, поле поиска и чип избранного кликабельны и в обычном режиме.

## CS2 Nade Sheet Studio — конструктор (Linux / Windows)

Studio — отдельное локальное приложение: `nade_sheet_app.py` поднимает
веб-интерфейс только на `127.0.0.1` (stdlib Python, случайный порт при занятом
8765, сессионный токен в URL, CSP, проверка `Host`) и открывает его в системном
браузере. Интернет не нужен. Запуск:

```bash
cd ~/cs2-nade-sheet
./run.sh studio            # Linux (или ./cs2-nade-sheet; на Linux также ярлык из packaging/linux)
./nade_sheet_ctl studio
python3 nade_sheet_app.py --no-browser --port 8765   # без авто-открытия браузера
```

На Windows — `NadeSheet.bat` (см. раздел «Windows»).

Вкладки Studio:

- **Бинды** — все 15 действий оверлея (показать/скрыть, карта, тип, страницы,
  сторона, поиск, избранное, фото, мышь, помощь `?`, Студия, reload).
  Кнопка **«Записать»** ловит нажатую комбинацию (браузер не отдаёт `Super`,
  поэтому `Super` при необходимости впиши вручную, напр. `Super+Alt+M`).
  При сохранении проверяются формат и дубли; на Linux Studio перегенерирует
  `~/.config/sway/nade-sheet.conf` (резервная копия `.bak`), делает
  `swaymsg reload` и шлёт оверлею `reload` — всё применяется без перезапуска.
  На Windows бинды сохраняются в `data/config.json` (оверлей читает их при
  старте/reload).
- **Оформление** — цвета (акцент, фон/рамки панели и карточек, тексты, консоль,
  чипы, звёзды), раскладка (ширина панели, отступ, прозрачность, масштаб
  шрифтов, зазор карточек, ширина фото, вкл/выкл фото), заголовок и своя
  строка-подсказка в подвале; предпросмотр и сброс к значениям по умолчанию.
  Сохранение пишет `data/config.json` и мгновенно обновляет оверлей.
- **Свои раскидки** — форма «карта / тип / сторона / откуда / куда / техника /
  движение / точность / консоль `setpos …; setang …` / описание / автор /
  YouTube / ссылка / время в воздухе / картинка-подсказка (JPG/PNG/WebP/GIF, до
  15 МБ)». Свои раскидки хранятся в `data/custom_lineups.json`, картинки — в
  `data/img/custom_<id>.<ext>`; их можно редактировать и удалять. В оверлее
  карточка получает бейдж **`СВОЯ РАСКИДКА`** (и `· БЕЗ SETPOS`, если консоль
  не задана), участвует в поиске, избранном и фильтрах; для новых карт
  добавляется свой чип карты. Импорт картинки использует Pillow (если он не
  установлен — картинка игнорируется с предупреждением, текст сохраняется).
- **Обновления** — URL манифеста, канал `stable/beta`, публичный ключ Ed25519,
  авто-проверка, кнопка «Проверить обновления», установка с прогрессом,
  история и откат к резервной копии.
- **Помощь** — краткая справка и кнопки управления оверлеем (показать/скрыть,
  помощь, reload).

Оверлей и Studio общаются через тот же сокет `$XDG_RUNTIME_DIR/cs2-nade-sheet.sock`:
после сохранения настроек Studio шлёт `{"cmd":"reload"}`, а если оверлей не
запущен — просто сохраняет файлы. Конфигурация — `data/config.json`
(создаётся при первом сохранении; отсутствие файла = значения по умолчанию).
Пользовательские файлы (`data/config.json`, `data/favorites.json`,
`data/custom_lineups.json`, свои картинки) никогда не перезаписываются
обновлениями.

### Бинды Sway

Бинды лежат в `~/.config/sway/nade-sheet.conf` и подключены в конец
`~/.config/sway/config` строкой `include ~/.config/sway/nade-sheet.conf`
(резервная копия исходного конфига — `~/.config/sway/config.bak-nade-sheet`).
Файл генерируется из `data/config.json` (`nade_config.write_sway_conf`).
После ручного изменения: `swaymsg reload` (или просто сохрани в Studio → Бинды).
Если `swaymsg` недоступен, Studio покажет предупреждение, а конфиг сохранится.

В самой панели выбраны фильтры «карта / тип / сторона» и страница; при смене карты
сторона и тип автоматически сбрасываются, если для новой карты ничего нет.
Фильтры и выбор карты запоминаются в `$XDG_RUNTIME_DIR/cs2-nade-sheet.state.json`
(видимость не запоминается).

## Управление из терминала

`nade_sheet_ctl` (или те же команды через `run.sh`) общается с оверлеем по сокету
`$XDG_RUNTIME_DIR/cs2-nade-sheet.sock`:

```bash
cd ~/cs2-nade-sheet
./nade_sheet_ctl status
./nade_sheet_ctl toggle | show | hide
./nade_sheet_ctl next-map | prev-map | set-map office
./nade_sheet_ctl next-type | prev-type | set-type smoke
./nade_sheet_ctl next-side | set-side ct
./nade_sheet_ctl next-page | prev-page | set-page 3
./nade_sheet_ctl toggle-images | set-images on|off
./nade_sheet_ctl toggle-mouse | set-mouse on|off
./nade_sheet_ctl open-search | close-search | toggle-search
./nade_sheet_ctl set-query ramp jungle | clear-search
./nade_sheet_ctl toggle-fav-only | set-fav-only on|off
./nade_sheet_ctl toggle-favorite <id>
./nade_sheet_ctl toggle-help | open-help | close-help | set-help on|off
./nade_sheet_ctl studio            # запустить конструктор (веб-UI в браузере)
./nade_sheet_ctl reload
./nade_sheet_ctl --json status
```

В `status` также показываются `helpOpen` (открыта ли «?»), `version`,
`customCount` (число своих раскидок). Например:
`Оверлей: скрыт | Mirage (mirage) | тип: все | сторона: все | стр. 1/53 | найдено: 127 | фото: вкл | мышь: выкл | избр.: 0 | поиск: — | v2.0.0 | своих: 0`.

`run.sh <команда>` эквивалентен `nade_sheet_ctl`, но при необходимости сам
поднимает оверлей.

## Как устроен click-through

- Окно GTK3, `GtkLayerShell`: слой `overlay`, `keyboard_mode=NONE`,
  `exclusive_zone=-1`, якорь `TOP|RIGHT`, отступ 16px, панель 720×1048.
- На `realize`/показ вызывается `Gdk.Window.set_pass_through(True)` и дополнительно
  через `libwayland-client` (`wl_proxy_marshal_flags`) создаётся `wl_region` из
  прямоугольников кнопок (чипы + кнопки подвала) и ставится в
  `wl_surface.set_input_region` в том же коммите, что и кадр. Это нужно потому,
  что `set_pass_through(True)` в GTK 3.24.52 на Wayland выставляет
  `set_input_region(nil)`, а `nil` по протоколу означает «вся поверхность».
  В итоге мышь и клавиатура проходят в игру везде, кроме самих кнопок (чипы,
  звёздочки, поиск, кнопки подвала), а клавиатурный фокус остаётся на CS2
  (`keyboard_mode=NONE`). В режиме мыши регион заменяется на всю панель
  (`0,0,720×1048`), чтобы она забирала клики и колесо; при выключении
  возвращается регион из прямоугольников кнопок. На время ввода поиска
  `keyboard_mode` становится `EXCLUSIVE` (клавиатура у оверлея), затем
  возвращается `NONE` и фокус снова у CS2.
- Панель отрисовывается Cairo + Pango на полностью прозрачном RGBA-визуале;
  картинки — `GdkPixbuf` → cairo surface с LRU-кэшем (200 кадров).

## Файлы

```
~/cs2-nade-sheet/
├── overlay.py            # Linux/Wayland: GTK3 + gtk-layer-shell оверлей, сокет, отрисовка
├── overlay_win.py        # Windows: tkinter + Win32 layered click-through оверлей, хоткеи
├── nade_config.py        # единая конфигурация, бинды, тема, свои раскидки, Sway-конфиг
├── updater.py            # обновления: манифест, SHA-256, Ed25519, распаковка, откат
├── nade_sheet_app.py     # Studio: локальный HTTP-сервер и JSON API (stdlib)
├── studio.html           # Studio: веб-интерфейс (встроен токен сессии)
├── NadeSheet.bat         # Windows: запуск Studio (exe, если рядом, иначе из исходников)
├── OverlayWindows.bat    # Windows: запуск оверлея (exe, если рядом, иначе из исходников)
├── cs2-nade-sheet        # Linux-лаунчер Studio (создаётся в релизном архиве)
├── nade_sheet_ctl        # CLI-контроллер (сокет)
├── run.sh                # start/stop/restart/toggle/status/studio/apply-restart
├── VERSION               # текущая версия приложения (2.0.0)
├── README.md
├── PUBLISHING.md         # пошаговая публикация на GitHub, релизы, обновления
├── nade_sheet_public_key.txt # публичный ключ Ed25519 для проверки обновлений
├── .gitignore / .gitattributes
├── .github/workflows/    # build-windows-exe.yml (сборка .exe), release.yml (релизы по тегу)
├── data/
│   ├── lineups.json      # база: meta + 1267 записей
│   ├── config.json       # настройки пользователя (создаётся Studio)
│   ├── favorites.json    # избранные раскидки по картам (создаётся при первом ★)
│   ├── custom_lineups.json # свои раскидки (создаётся Studio)
│   ├── update_state.json # информация о последнем обновлении/откате (не коммитится)
│   └── img/<id>.jpg      # 1258 превью (~22 МБ) + custom_<id>.<ext> (свои не коммитятся)
├── packaging/
│   ├── linux/            # install-desktop.sh, иконка SVG
│   └── windows/          # NadeSheet.bat, OverlayWindows.bat, install-shortcuts.ps1,
│                         # build-exe.ps1, pyi_rth_home.py, README-windows.txt
└── tools/
    ├── fetch_csnades.py  # сбор/обновление lineups.json с csnades.gg (с кэшем)
    ├── fetch_images.py   # фоновая загрузка/подготовка превью для data/img
    └── make_release.py   # сборка zip-архивов Linux/Windows + update-manifest.json
```

Логи: `$XDG_RUNTIME_DIR/cs2-nade-sheet.log`, pid: `$XDG_RUNTIME_DIR/cs2-nade-sheet.pid`.
Временные файлы/хуки: `data/updater/` (лог перезапуска и helper-скрипты).

### Поля записи `data/lineups.json`

`id, source, sourceUrl, community, map, type (smoke|flash|molotov|he), side (t|ct|any),
titleFrom, titleTo, technique (left|right|both|left_jump|right_jump|both_jump|…),
movement (stationary|walking|running|crouched_…), precision (loose|precise|very_precise),
airTime, description, console, setpos, setang, hasSetpos, slug, video, youtube`.

Для community-записей `hasSetpos=false`, `console=""`, а `youtube` — ID ролика.
У 786 official-записей `console` — валидная строка `setpos …;setang …`.

## Обновление базы и картинок

Требуется Python 3 с Pillow (`python3-pil`) для сборки; для работы оверлея —
`python-gobject`, `python-cairo`, `gtk3`, `gtk-layer-shell`.

```bash
cd ~/cs2-nade-sheet
python3 tools/fetch_csnades.py --workers 20   # пересобрать data/lineups.json (кэш /tmp/opencode/csn_cache)
python3 tools/fetch_images.py  --workers 24   # докачать/пересобрать data/img (кэш /tmp/opencode/img_raw_cache)
./nade_sheet_ctl reload                       # применить без перезапуска
```

Кэши в `/tmp/opencode` ускоряют повторный запуск; их можно удалить.
`fetch_images.py` поддерживает `--maps mirage,dust2`, `--limit N`, `--force`,
`--official-only`, `--community-only`, `--width`, `--quality`.

Источники: `https://csnades.gg` — страницы official-раскидок (встроенный JSON),
community API `/api/server/community/<map>/<type>/<slug>`, превью
`assets.csnades.gg/nades/<asset>/thumbnail.webp`, а для community —
`i.ytimg.com/vi/<youtubeId>/…`. Данные принадлежат их авторам.

## Отдельное приложение (Linux / Windows)

**Linux (CachyOS/Arch и др.).** Приложение — это каталог `cs2-nade-sheet` с
Python-скриптами и лаунчерами; при желании ярлык в меню:

```bash
# в распакованном релизе/каталоге приложения
./cs2-nade-sheet                         # открыть Studio в браузере (или ./run.sh studio)
./packaging/linux/install-desktop.sh     # ярлык «CS2 Nade Sheet Studio» в меню приложений
```

Зависимости Linux: Python 3, `python-gobject`, `python-cairo`, `gtk3`,
`gtk-layer-shell` (для оверлея), Pillow (для фото/импорта картинок),
`cryptography` (для проверки подписи обновлений; без неё — только если публичный
ключ не задан). Studio и обновления работают на stdlib.

**Windows 10/11.** Нужен Python 3.10+ с tcl/tk (официальный установщик с
python.org), `pillow` и `cryptography` (`py -3 -m pip install pillow cryptography`).
В каталоге приложения:

- **Готовый portable-пакет `.exe`** (рекомендуется, Python не нужен):
  `CS2NadeSheetStudio.exe` — Studio, `CS2NadeSheetOverlay.exe` — оверлей;
  рядом лежат `data/lineups.json`, `data/img/`, `VERSION`, `studio.html`,
  `README-WINDOWS.txt`. Данные пользователя создаются в `data/` рядом с exe.
  Автоустановка обновлений в `.exe`-режиме намеренно отключена (обновление —
  заменой папки из нового релиза с сохранением своих данных);
- `NadeSheet.bat` — запуск Studio (сам выберет `.exe`, если он рядом, иначе
  `nade_sheet_app.py` и откроет `http://127.0.0.1:…` в браузере);
- `OverlayWindows.bat` — запуск оверлея (`.exe`, если рядом, иначе
  `overlay_win.py`: tkinter + Win32 `WS_EX_LAYERED | WS_EX_TRANSPARENT |
  WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE`, глобальные хоткеи через
  `WH_KEYBOARD_LL`, режим мыши, поиск, избранное, свои раскидки, кнопка `?`;
  читает те же `data/config.json`, `data/lineups.json`, `data/favorites.json`,
  `data/custom_lineups.json`; общается со Studio по localhost TCP: случайный
  порт в `%TEMP%\cs2-nade-sheet.port`).
- **Особенности Windows-оверлея (2.0.1):**
  - В CS2 выбери режим **«Полноэкранный без рамки» (Borderless / Fullscreen
    Windowed)** — поверх эксклюзивного fullscreen-окна Windows-оверлей не
    рисуется. Оверлей не забирает фокус и не меняет файлы игры.
  - **DPI 100–200 %** поддерживается: окно и шрифты масштабируются под
    системный DPI (чёткий текст, без «мыла» и смещённых кликов).
  - **Клики в обычном режиме:** кликабельны только интерактивные элементы
    (чипы карт/типов/сторон, «★ Избранное», ★ на карточках, поиск, `?`,
    кнопки подвала) — можно нажимать без включения «режима мыши» (`Win+F10`);
    остальные клики проходят в игру. Колёсико листает страницы в режиме мыши.
  - **Поиск:** `Win+F11` (или клик по строке поиска) активирует поле, `Enter`/
    `Esc` возвращают фокус игре; `×` очищает запрос.
  - **Бинды:** после сохранения в Studio нажми `Win+F8` (или «Сохранить бинды» —
    Studio сама шлёт `reload`), оверлей перечитает конфиг, не сбрасывая
    выбранную карту/фильтры/страницу. Браузер на Windows не записывает клавишу
    Win — бинды с ней вписывай вручную (`Super+F1` или `Win+F1`).
  - **Если что-то не так:** ошибки запуска/отрисовки пишутся в
    `data\overlay-error.log` и `data\studio-error.log` — приложи их к отчёту.
- `powershell -ExecutionPolicy Bypass -File packaging\windows\install-shortcuts.ps1` —
  ярлыки в меню «Пуск» и на рабочем столе (для `.exe` или `.bat`);
- `powershell -ExecutionPolicy Bypass -File packaging\windows\build-exe.ps1` —
  сборка `.exe` через PyInstaller (результат — `dist\CS2NadeSheet\` и
  `dist\CS2NadeSheet-<версия>-windows-x86_64-exe.zip`); то же автоматически
  делает GitHub Actions (`.github/workflows/build-windows-exe.yml` и
  `release.yml`).

> **Проверка и ограничения.** `.exe` собраны PyInstaller 6.22.3 (Windows Python
> 3.12.16) под portable Wine 12 и проверены в headless Sway/Wayland: Studio
> отвечает на `/api/ping` и `/api/state`, сохраняет оформление, запускает
> соседний `CS2NadeSheetOverlay.exe` и видит его статус; оверлей создаёт окно,
> отвечает на команды `toggle/help/карта/тип/мышь`, получает `reload` от Studio,
> рисует панель и помощь. Для 2.0.1 логика Windows-оверлея дополнительно
> покрыта headless-тестами (хоткеи и проглатывание key-up Win, DPI-пересчёт
> координат/текста, click-through и опрос курсора над кнопками, сохранение
> выбора при reload, LRU-кэш фото). На реальной Windows 10/11 с CS2 не
> проверялось: глобальные хоткеи `WH_KEYBOARD_LL`, click-through поверх
> borderless-CS2 и шрифты tkinter нужно проверить на живой системе; при
> необходимости поправим.

## Удалённые обновления кода и приложения

Studio → **Обновления** (или напрямую `updater.py`) умеет обновлять и код, и
всё приложение на Linux и Windows из одного zip-архива:

1. **Манифест** (JSON по HTTPS, `file://` или `владелец/репозиторий` GitHub →
   `https://raw.githubusercontent.com/<owner>/<repo>/main/update-manifest.json`):

```json
{
  "version": "2.1.0",
  "channel": "stable",
  "notes": "Что нового",
  "published": "2026-12-20T10:00:00Z",
  "platforms": {
    "linux-x86_64": {
      "url": "cs2-nade-sheet-linux-x86_64-2.1.0.zip",
      "sha256": "…64 hex…",
      "size": 123456,
      "signature": "…Ed25519 base64/hex…"
    },
    "windows-x86_64": { "…": "…" }
  }
}
```

2. Проверяются версия (семантическое сравнение), канал (`stable`/`beta`),
   наличие сборки для платформы (`linux-x86_64` / `windows-x86_64`), SHA-256 и
   **подпись Ed25519** строки `"<version>|<platform>|<sha256>"`, если в
   настройках задан публичный ключ. Без ключа подпись не проверяется.
3. Архив скачивается с ограничением 512 МБ, распаковывается с защитой от
   zip-slip и символических ссылок, проверяется наличие обязательных файлов.
4. Перед заменой создаётся резервная копия `<каталог>.backup-<версия>-<дата>`
   рядом с приложением. **Пользовательские данные** (`data/config.json`,
   `data/favorites.json`, `data/custom_lineups.json`, `data/update_state.json`,
   `data/img/custom_*`) никогда не перезаписываются.
5. На Linux перезапускаются оверлей (`run.sh apply-restart`, с сохранением
   видимости) и Studio (helper-скрипт ждёт выхода процесса и запускает новый);
   страница Studio сама переподключается к новой версии. На Windows при запуске
   из исходников создаётся `data/updater/restart-*.cmd`. В portable `.exe`-сборке
   установка и откат через приложение отключены (кнопка установки скрыта,
   API возвращает понятную ошибку): новую версию ставят заменой папки из
   свежего релиза с сохранением пользовательских данных.
6. В Studio есть список резервных копий и кнопка **«Откатить»** — код
   возвращается к бэкапу, пользовательские данные остаются текущими.

### Публикация релиза

```bash
# один раз: сгенерировать ключ подписи (private НИКОМУ не показывать!)
python3 tools/make_release.py --generate-key keys
# публичный ключ keys/ed25519_public.txt вставить в Studio → Обновления → public_key

# сборка архивов Linux + Windows и манифеста
python3 tools/make_release.py \
  --version 2.1.0 \
  --notes "Что нового" \
  --base-url https://example.com/cs2-nade-sheet/releases \
  --out-dir dist/release \
  --private-key keys/ed25519_private.pem

# быстрая сборка без тяжёлых data/img (для тестов)
python3 tools/make_release.py --version 2.1.0 --no-images --out-dir /tmp/rel
```

В `dist/release` появятся `cs2-nade-sheet-linux-x86_64-<ver>.zip`,
`cs2-nade-sheet-windows-x86_64-<ver>.zip`, `update-manifest.json` и
`SHA256SUMS.txt`.

**GitHub Releases (рекомендуется).** В репозитории уже настроены workflow:
- `.github/workflows/release.yml` по тегу `vX.Y.Z` (совпадающему с `VERSION`)
  собирает zip-архивы Linux/Windows, подписанный `update-manifest.json` (если
  в секретах репозитория задан `ED25519_PRIVATE_KEY`), Windows `.exe`-архив и
  создаёт GitHub Release со всеми файлами;
- `.github/workflows/build-windows-exe.yml` собирает `.exe` при каждом пуше в
  `main` и кладёт архив в артефакты Actions.

Выпуск релиза:

```bash
git tag v2.0.0
git push origin v2.0.0
```

Пользователи указывают в Studio → Обновления URL
`https://github.com/<владелец>/<репозиторий>/releases/latest/download/update-manifest.json`
и публичный ключ из `nade_sheet_public_key.txt`. В локальном манифесте без
`--base-url` ссылки на zip относительные — тогда манифест и оба архива должны
лежать в одном каталоге/релизе. Подробная инструкция по GitHub (включая ручную
загрузку релиза) — в [`PUBLISHING.md`](PUBLISHING.md).

В архив входят код, `tools/`, `packaging/`, `VERSION` (версия релиза),
`data/lineups.json` и `data/img/`, а также готовые лаунчеры: для Linux —
`cs2-nade-sheet`, для Windows — `NadeSheet.bat` и `OverlayWindows.bat`.

## Проверка после установки

```bash
swaymsg -t get_tree | grep -i 'Counter-Strike'   # фокус остаётся на CS2
cat ~/.config/sway/nade-sheet.conf               # бинды на месте
sway -C -c ~/.config/sway/config                 # конфиг валиден
./nade_sheet_ctl status
./nade_sheet_ctl open-help                       # «?»: список всех биндов
curl -s http://127.0.0.1:8765/api/ping           # Studio запущен (порт см. в выводе)
```

## Лицензия

Проект распространяется по лицензии [MIT](LICENSE) © 2026 justkysdude.
Данные раскидок и изображения взяты из открытой базы csnades.gg и принадлежат
их авторам.
