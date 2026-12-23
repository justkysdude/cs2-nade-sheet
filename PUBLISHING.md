# Публикация CS2 Nade Sheet на GitHub — подробная инструкция

Здесь по шагам: как создать репозиторий, залить проект, настроить подпись
обновлений, выпустить релиз `v2.0.0`, проверить его и как потом обновлять код и
выпускать новые версии. Ничего из уже сделанного в проекте переделывать не
нужно: git-репозиторий, `.gitignore`, GitHub Actions, ключ подписи, публичный
ключ и локальные релизные архивы уже подготовлены.

> **Обозначения:** `ЛОГИН` — твой логин на GitHub, `cs2-nade-sheet` — имя
> репозитория (можешь выбрать другое, тогда подставляй его в ссылки).

---

## 0. Что уже готово в папке `~/cs2-nade-sheet`

| Файл / папка | Зачем |
|---|---|
| `README.md` | описание проекта для посетителей GitHub |
| `PUBLISHING.md` | эта инструкция |
| `VERSION` | текущая версия `2.0.0`; должна совпадать с тегом релиза |
| `.gitignore` | не даёт закоммитить `keys/`, `dist/`, `__pycache__`, личные `data/config.json`, `data/favorites.json`, `data/custom_lineups.json` и т. п. |
| `.gitattributes` | правильные переводы строк для `.bat`/`.ps1`/`.sh` |
| `.github/workflows/build-windows-exe.yml` | автосборка Windows `.exe` при пуше в `main` (артефакт можно скачать во вкладке Actions) |
| `.github/workflows/release.yml` | автосборка релиза по тегу `vX.Y.Z`: zip для Linux/Windows, подписанный `update-manifest.json`, Windows `.exe`-архив, SHA-суммы и публикация GitHub Release |
| `nade_sheet_public_key.txt` | публичный ключ Ed25519 для проверки подписанных обновлений (его вставляют пользователи в Studio → Обновления) |
| `keys/ed25519_private.pem` | **закрытый** ключ подписи; лежит только локально, в git не попадает (папка `keys/` в `.gitignore`). **Никому не показывай и не загружай на GitHub!** |
| `keys/ed25519_public.txt` | копия публичного ключа (то же, что `nade_sheet_public_key.txt`) |
| `dist/release/` | уже собранные локально файлы релиза `v2.0.0` (на случай ручной загрузки, если не хочешь ждать Actions) |
| `dist/CS2NadeSheet/` | распакованный Windows `.exe`-пакет, собранный под Wine (проверенный) |
| `dist/release/CS2NadeSheet-2.0.0-windows-x86_64-exe.zip` | Windows `.exe`-пакет: единый `CS2NadeSheet.exe` |

`dist/` и `keys/` исключены из git — на GitHub они не попадут, если специально
не добавить их через `git add -f` (не надо).

---

## 1. Что понадобится

1. Аккаунт GitHub (бесплатный): <https://github.com/signup>.
2. `git` в терминале (в этом окружении уже установлен, версия 2.56.1).
3. Терминал в папке проекта: `cd ~/cs2-nade-sheet`.

Проверка:

```bash
cd ~/cs2-nade-sheet
git --version
```

---

## 2. Настроить git (один раз)

Укажи имя и email, которые будут авторами коммитов. Лучше использовать email,
привязанный к GitHub-аккаунту; если не хочешь светить настоящий email — включи
на GitHub «Keep my email addresses private» (Settings → Emails) и возьми адрес
вида `ID+ЛОГИН@users.noreply.github.com`.

```bash
git config --global user.name "Твоё Имя или ник"
git config --global user.email "твой@email или noreply-адрес"
git config --global init.defaultBranch main
```

Проверить:

```bash
git config --global --list
```

---

## 3. Создать пустой репозиторий на GitHub

1. Открой <https://github.com> и войди (или зарегистрируйся).
2. В правом верхнем углу нажми **`+`** → **New repository**.
3. Заполни поля:
   - **Owner** — твой аккаунт (или организация, если есть).
   - **Repository name** — `cs2-nade-sheet`.
   - **Description** — например:
     `Click-through оверлей-шпаргалка по раскидкам CS2 для Sway/Linux и Windows + Студия и обновления`.
   - **Public** — **обязательно Public**, чтобы другие могли скачивать
     релизы и манифест обновлений без логина. (Если позже захочешь Private —
     учти: ссылки на релизы и манифест без авторизации работать не будут.)
   - **Add a README file**, **Add .gitignore**, **Choose a license** —
     **НЕ включай** (ничего не отмечай). Все эти файлы уже есть в проекте,
     иначе на GitHub получится лишний коммит и первый `git push` будет
     отклонён.
4. Нажми зелёную кнопку **Create repository**.
5. На открывшейся странице «Quick setup» скопируй HTTPS-адрес репозитория:
   `https://github.com/ЛОГИН/cs2-nade-sheet.git`
   (или переключись на SSH и скопируй `git@github.com:ЛОГИН/cs2-nade-sheet.git`).

---

## 4. Первый коммит и загрузка на GitHub

В проекте git-репозиторий уже инициализирован, файлы подготовлены к коммиту
(или выполни команды ниже — они безопасны и повторно).

```bash
cd ~/cs2-nade-sheet

# посмотреть, что попадёт в коммит (ключи, dist и личные данные не должны светиться!)
git status --short

# первый коммит
git commit -m "CS2 Nade Sheet v2.0.0: оверлей, Студия, обновления, Windows"

# привязать удалённый репозиторий (подставь свой ЛОГИН)
git remote add origin https://github.com/ЛОГИН/cs2-nade-sheet.git
# если remote уже был добавлен:
# git remote set-url origin https://github.com/ЛОГИН/cs2-nade-sheet.git

git branch -M main
git push -u origin main
```

Если репозиторий ещё не инициализирован (на всякий случай):

```bash
git init -b main
git add -A
git commit -m "CS2 Nade Sheet v2.0.0: оверлей, Студия, обновления, Windows"
git remote add origin https://github.com/ЛОГИН/cs2-nade-sheet.git
git push -u origin main
```

### Авторизация при `git push`

GitHub не принимает пароль от аккаунта в HTTPS. Нужен **Personal Access Token**
(или SSH-ключ).

**Вариант А. Personal Access Token (проще всего):**

1. GitHub → аватар справа сверху → **Settings**.
2. Слева внизу **Developer settings**.
3. **Personal access tokens** → **Tokens (classic)** →
   **Generate new token** → **Generate new token (classic)**.
4. Заполни:
   - **Note** — например `cs2-nade-sheet push`.
   - **Expiration** — 30/90 дней или «No expiration» (на свой риск).
   - **Select scopes** — поставь галочку **`repo`** (даёт доступ к твоим
     репозиториям; можно выбрать fine-grained token с доступом только к
     `cs2-nade-sheet` и правом **Contents: Read and write**).
5. Нажми **Generate token**, скопируй токен (`ghp_...` или `github_pat_...`) —
   он показывается один раз.
6. При `git push` терминал спросит:
   - `Username for 'https://github.com':` → введи **логин GitHub**;
   - `Password for 'https://ЛОГИН@github.com':` → вставь **токен** (пароль не
     отображается — это нормально) и нажми Enter.

Чтобы не вводить токен каждый раз (хранится в открытом виде в
`~/.git-credentials`, только для личного компьютера):

```bash
git config --global credential.helper store
# после первого успешного push токен сохранится
```

**Вариант Б. SSH-ключ:**

```bash
ssh-keygen -t ed25519 -C "твой@email" -f ~/.ssh/id_ed25519 -N ""
cat ~/.ssh/id_ed25519.pub
```

Скопируй выведенную строку `ssh-ed25519 ...`, открой GitHub → **Settings** →
**SSH and GPG keys** → **New SSH key** → вставь в **Key** → **Add SSH key**.
Проверь и смени remote на SSH:

```bash
ssh -T git@github.com          # ответ: "Hi ЛОГИН! You've successfully authenticated..."
git remote set-url origin git@github.com:ЛОГИН/cs2-nade-sheet.git
git push -u origin main
```

### Частые ошибки при первом push

| Ошибка | Что делать |
|---|---|
| `remote: Support for password authentication was removed` | Использовать токен или SSH (см. выше), а не пароль. |
| `remote: Repository not found` | Опечатка в `ЛОГИН`/имени репозитория или репозиторий не создан. Проверь: `git remote -v`. |
| `Updates were rejected because the remote contains work...` | На GitHub при создании отметили README/.gitignore. Проще всего удалить репозиторий (Settings → Danger Zone → Delete) и создать заново пустым, либо `git pull --rebase origin main`, затем `git push`. |
| `remote origin already exists` | `git remote set-url origin https://github.com/ЛОГИН/cs2-nade-sheet.git`. |
| `Permission denied (publickey)` | SSH-ключ не добавлен в GitHub или не тот аккаунт; используй HTTPS с токеном. |

---

## 5. Проверить, что всё загрузилось

1. Обнови страницу `https://github.com/ЛОГИН/cs2-nade-sheet`.
2. Вкладка **Code**: должны быть `README.md`, `overlay.py`, `overlay_win.py`,
   `nade_sheet_app.py`, `studio.html`, `updater.py`, `nade_config.py`,
   `minimap.py`, `data/lineups.json`, `data/img/...` (~1258 картинок),
   `data/radars/...` (2D-радары), `packaging/`, `tools/`,
   `.github/workflows/`. Файлов `data/config.json`, `keys/...`, `dist/...` там
   быть **не должно**.
3. Зелёная кнопка **Code** → **Download ZIP** — так проект скачают другие.
4. Вкладка **Actions**: после push автоматически стартует workflow
   **Build Windows EXE** (`windows-latest` соберёт `.exe`). Дождись зелёной
   галочки; внутри запуска внизу раздел **Artifacts**:
   - `CS2NadeSheet-windows-exe-<sha>` — zip с единым `CS2NadeSheet.exe`
     (Studio + оверлей);
   - `CS2NadeSheet-windows-bundle-<sha>` — распакованный каталог.
   Артефакты Actions хранятся 14 дней; постоянные файлы для скачивания — в
   **Releases** (следующие шаги).

Если в логе Actions видно `Не найден ...` или ошибка pip/PyInstaller — напиши,
разберём. Сборка `.exe` под Wine локально уже проверена; на `windows-latest`
используется тот же `packaging/windows/build-exe.ps1`.

---

## 6. Ключ подписи и секрет GitHub (один раз)

Обновления проверяют подпись Ed25519 манифеста. Пара ключей уже создана:

- **закрытый** ключ: `keys/ed25519_private.pem` (только локально, в git не
  коммитится; сделай его резервную копию в надёжном месте);
- **публичный** ключ: `nade_sheet_public_key.txt` в корне репозитория
  (его видят пользователи и вставляют в Studio → Обновления).

Чтобы GitHub Actions подписывал манифест при выпуске релиза, добавь закрытый
ключ в секреты репозитория:

1. Открой репозиторий → вкладка **Settings**.
2. Слева **Secrets and variables** → **Actions**.
3. Кнопка **New repository secret**.
4. Поля:
   - **Name**: `ED25519_PRIVATE_KEY` (ровно так, заглавными).
   - **Secret**: вставь **всё содержимое** файла `keys/ed25519_private.pem`
     (посмотреть: `cat ~/cs2-nade-sheet/keys/ed25519_private.pem`), включая
     строки `-----BEGIN PRIVATE KEY-----` и `-----END PRIVATE KEY-----`.
5. **Add secret**.

> Если секрета нет, workflow Release соберёт **неподписанный** манифест и
> предупредит в логе. Пользователи, у которых в Studio указан публичный ключ,
> такой релиз установить не смогут («в манифесте нет подписи»). Поэтому для
> реальных релизов секрет `ED25519_PRIVATE_KEY` обязателен.
>
> Если закрытый ключ потерян/скомпрометирован: сгенерируй новую пару
> `python3 tools/make_release.py --generate-key keys`, закоммить новый
> `nade_sheet_public_key.txt`, обнови секрет `ED25519_PRIVATE_KEY` и выпусти
> новый релиз. Пользователям придётся обновить публичный ключ в Studio.

---

## 7. Выпустить первый релиз `v2.0.0`

### Вариант А (рекомендуется): тег → GitHub Actions сам соберёт и опубликует

Номер версии в теге должен совпадать с файлом `VERSION` (сейчас `2.0.0`),
workflow специально проверяет это и падает с понятной ошибкой при расхождении.

```bash
cd ~/cs2-nade-sheet
git tag v2.0.0
git push origin v2.0.0
```

Что произойдёт:

1. Запустится workflow **Release** (вкладка Actions).
2. Job `linux-archive` (Ubuntu) соберёт `cs2-nade-sheet-linux-x86_64-2.0.0.zip`.
3. Job `windows-exe` (Windows) соберёт `CS2NadeSheet-2.0.0-windows-x86_64-exe.zip`
   с единым `CS2NadeSheet.exe` и прогонит `--version` / `--selftest`.
4. Job `publish` соберёт подписанный `update-manifest.json` (платформа
   `windows-x86_64` ссылается на `.exe`-архив), `SHA256SUMS.txt`, создаст
   GitHub Release **v2.0.0** и прикрепит 4 файла. В логе `publish` будет
   ссылка на релиз.

Открой `https://github.com/ЛОГИН/cs2-nade-sheet/releases` — там должен быть
релиз `CS2 Nade Sheet 2.0.0` с файлами. Если workflow упал — открой Actions →
Release → последний запуск → job с красным крестиком → шаг с ошибкой; текст
ошибки можно прислать мне.

### Вариант Б: ручной запуск workflow

Если нужно пересобрать релиз для уже существующего тега без нового push:

1. Вкладка **Actions** → слева **Release** → кнопка **Run workflow**.
2. **Use workflow from**: `main`; **Тег релиза**: `v2.0.0` (тег должен уже
   существовать: `git push origin v2.0.0`).
3. **Run workflow**. Если релиз `v2.0.0` уже есть, файлы в нём будут
   перезаписаны (`gh release upload --clobber`).

### Вариант В: загрузить релиз вручную (если не хочешь ждать Actions)

Готовые файлы уже лежат в `~/cs2-nade-sheet/dist/release/`:

- `cs2-nade-sheet-linux-x86_64-2.0.0.zip`
- `CS2NadeSheet-2.0.0-windows-x86_64-exe.zip`
- `update-manifest.json` (подписан ключом `keys/ed25519_private.pem`)
- `SHA256SUMS.txt`

Порядок на GitHub:

1. Репозиторий → справа **Releases** → **Draft a new release**.
2. **Choose a tag** → введи `v2.0.0` → **Create new tag on publish**
   (или выбери уже существующий тег `v2.0.0`).
3. **Release title**: `CS2 Nade Sheet 2.0.0`.
4. Описание — можно скопировать из уже созданного релиза или написать своё.
5. Блок **Attach binaries** — перетащи туда все 4 файла из
   `~/cs2-nade-sheet/dist/release/`.
6. Нажми **Publish release**.

> Важно: в локальном `update-manifest.json` ссылки на архивы относительные
> (`cs2-nade-sheet-...zip`), поэтому манифест и оба zip-архива должны лежать в
> одном релизе (как в вариантах А/Б/В). Манифест из Actions содержит уже
> абсолютные ссылки на `releases/download/v2.0.0/...` — он тоже работает и
> при скачивании через `releases/latest/download/update-manifest.json`.

---

## 8. Ссылки для других людей и настройка обновлений

После публикации релиза:

| Что | Ссылка |
|---|---|
| Страница всех релизов (отсюда качают) | `https://github.com/ЛОГИН/cs2-nade-sheet/releases` |
| Последний релиз | `https://github.com/ЛОГИН/cs2-nade-sheet/releases/latest` |
| Windows `.exe`-архив (последний релиз) | `https://github.com/ЛОГИН/cs2-nade-sheet/releases/latest/download/CS2NadeSheet-2.0.0-windows-x86_64-exe.zip` |
| Исходники + данные для Linux | `https://github.com/ЛОГИН/cs2-nade-sheet/releases/latest/download/cs2-nade-sheet-linux-x86_64-2.0.0.zip` |
| Манифест обновлений | `https://github.com/ЛОГИН/cs2-nade-sheet/releases/latest/download/update-manifest.json` |

В ссылках `latest/download` имя файла должно совпадать с именем в **последнем**
релизе (с каждой новой версией в имени меняется номер). Для письма друзьям
проще давать общую ссылку на `releases/latest` или на `releases`.

Автообновление уже настроено в приложении: URL манифеста и публичный ключ
прописаны по умолчанию, пользователю ничего вводить не нужно. При желании их
можно изменить в **Обновления → Дополнительно**. Значения по умолчанию:
нужно указать:

- **URL манифеста**:
  `https://github.com/ЛОГИН/cs2-nade-sheet/releases/latest/download/update-manifest.json`
  (альтернатива: `ЛОГИН/cs2-nade-sheet`, если `update-manifest.json` лежит в
  корне ветки `main`; но у нас он в релизе, поэтому используй полный URL).
- **Публичный ключ Ed25519**: содержимое `nade_sheet_public_key.txt`
  (`6e443eef3ac002dd6e2dd8a0edbfb067f7e18a6abf1acd7734de51b8f2f4e24e`).
- Нажать **Сохранить настройки**, затем **Проверить обновления**.

Windows `.exe`-сборка обновляется так же, как и Linux: помощник `data\updater\apply-*.cmd`
ждёт выхода приложения, копирует файлы (`robocopy`) и запускает новый
`CS2NadeSheet.exe`. Пользовательские файлы `data/config.json`,
`data/favorites.json`, `data/custom_lineups.json` и `data/img/custom_*` при
замене пропускаются.

Проверить контрольные суммы скачанных архивов:

```bash
sha256sum -c SHA256SUMS.txt
```

---

## 9. Как обновлять репозиторий (добавлять изменения в код)

Каждый раз, когда меняешь код/данные/документацию:

```bash
cd ~/cs2-nade-sheet

# 1) посмотреть, что изменилось
git status
git diff              # можно по файлам: git diff -- overlay.py

# 2) добавить нужные файлы (или все изменения)
git add -A
# точечно: git add overlay.py README.md data/lineups.json

# 3) закоммитить с понятным сообщением
git commit -m "Кратко: что изменено (например, «Добавил карту Cache в избранное»)"

# 4) отправить на GitHub
git push
```

Что происходит после `git push`:

- код и документация сразу обновляются в ветке `main` на GitHub;
- если затронуты `.py`, `studio.html`, `VERSION`, `data/lineups.json`,
  `data/img/**`, `data/radars/**` или `packaging/windows/**`, автоматически
  пересобирается workflow **Build Windows EXE** (результат — в Actions →
  артефакты);
- **Release и уже скачанные пользователями версии от этого не меняются**,
  пока ты не выпустишь новый тег версии (см. следующий раздел).

**Правки прямо на сайте GitHub** (без терминала): открой файл → карандаш
**Edit** → изменения → **Commit changes** (можно выбрать «Commit directly to
main»). Либо **Add file → Upload files** для новых файлов (например, картинок
в `data/img/`). После правок на сайте перед следующими локальными изменениями
сделай `git pull`, иначе push будет отклонён.

**Полезные команды:**

```bash
git log --oneline -10        # последние коммиты
git show --stat HEAD         # что вошло в последний коммит
git pull --rebase origin main  # подтянуть правки с GitHub перед push
git push                     # отправить коммиты
```

Если `git push` пишет `rejected (fetch first)` / `non-fast-forward` — на GitHub
есть коммиты, которых нет локально (например, правил через сайт):

```bash
git pull --rebase origin main
# при конфликте: открой файл, исправь строки с <<<<<<< ======= >>>>>>>,
# затем: git add <файл> && git rebase --continue
git push
```

**Чего не коммитить** (уже в `.gitignore`, но проверяй `git status`):

- `keys/` и любые `*.pem`, `*.key` — закрытый ключ подписи;
- `dist/`, `build/`, `*.spec`, `__pycache__/`, `*.log`;
- личные `data/config.json`, `data/favorites.json`,
  `data/custom_lineups.json`, `data/update_state.json`, `data/updater/`,
  `data/img/custom_*` (это данные конкретного пользователя, у каждого свои).
- Не добавляй большие видео/архивы без необходимости: GitHub предупреждает
  при файлах >50 МБ и блокирует >100 МБ. Картинки в `data/img/` маленькие
  (~69 МБ всего, каждый файл <100 КБ), Git LFS не нужен.

**Обновить базу раскидок и 2D-радары:**

```bash
python3 tools/fetch_csnades.py     # lineups.json: официальные + community
python3 tools/fetch_images.py      # докачать новые фото в data/img
python3 tools/fetch_radars.py      # радары в data/radars + координаты броска
```

Порядок важен: `fetch_radars.py` дописывает `throwFrom`/`throwTo` в
`lineups.json`, поэтому запускай его после `fetch_csnades.py`.

---

## 10. Как выпустить новую версию (например, `2.1.0`)

1. Внеси изменения в код, проверь приложение.
2. Подними версию в файле `VERSION` (ровно `2.1.0`, без `v` и пробелов):

   ```bash
   cd ~/cs2-nade-sheet
   echo "2.1.0" > VERSION
   ```

   При желании обнови упоминания версии в `README.md` и в
   `package.json`-подобных местах (в проекте версия хранится в `VERSION`).
   Текст релиза на GitHub берётся из `release-notes.md`, если такой файл есть:
   напиши в нём, что нового, и закоммить вместе с версией.
3. Закоммить и отправь:

   ```bash
   git add -A
   git commit -m "v2.1.0: что нового"
   git push
   ```

4. Создай и отправь тег (тег должен совпадать с `VERSION`):

   ```bash
   git tag v2.1.0
   git push origin v2.1.0
   ```

5. Workflow **Release** соберёт подписанный манифест с версией `2.1.0`, новые
   zip-архивы и Windows `.exe`-пакет, создаст релиз `v2.1.0` и прикрепит файлы.
   Проверь Actions и страницу Releases.
6. Пользователи Linux/Windows (запуск из исходников) нажимают в Studio →
   Обновления → **Проверить обновления** → **Установить обновление**.
   Пользователи Windows `.exe`-сборки скачивают новый архив из Releases и
   заменяют папку, сохраняя свои данные.

Если нужно переделать уже выпущенный тег (например, забыл что-то в коммите):

```bash
# исправить файлы, закоммитить
git add -A && git commit -m "fix для v2.1.0"
git push

# переместить тег на новый коммит и перезаписать его на GitHub
git tag -f v2.1.0
git push origin v2.1.0 --force

# затем Actions → Release → Run workflow → тег v2.1.0 (или дождаться авто-запуска)
```

Или удалить тег и релиз и создать заново:

```bash
git push origin :refs/tags/v2.1.0   # удалить тег на GitHub
git tag -d v2.1.0                   # удалить локально
# на GitHub: Releases → релиз v2.1.0 → Delete
git tag v2.1.0 && git push origin v2.1.0
```

**Сборка релиза вручную (локально, без GitHub Actions):**

```bash
cd ~/cs2-nade-sheet

# Linux-архив + подписанный манифест (относительные ссылки на файлы)
python3 tools/make_release.py \
  --version 2.1.0 \
  --notes "Что нового в 2.1.0" \
  --platforms linux-x86_64 \
  --out-dir dist/release \
  --private-key keys/ed25519_private.pem

# Windows .exe собирается на Windows (packaging\windows\build-exe.ps1)
# или под Wine; затем манифест пересобирается с готовыми архивами:
python3 tools/make_release.py \
  --version 2.1.0 \
  --platforms linux-x86_64,windows-x86_64 \
  --linux-zip dist/release/cs2-nade-sheet-linux-x86_64-2.1.0.zip \
  --windows-exe-zip dist/CS2NadeSheet-2.1.0-windows-x86_64-exe.zip \
  --out-dir dist/release \
  --private-key keys/ed25519_private.pem
```

Затем либо загрузи файлы вручную в GitHub Release (Вариант В выше), либо
запушь тег и дай workflow собрать всё самому (Вариант А).

---

## 11. Если что-то пошло не так

| Проблема | Решение |
|---|---|
| Workflow Release пишет `Тег ... не совпадает с VERSION=...` | Исправь `VERSION`, закоммить, пересоздай/передвинь тег (см. раздел 10) и запусти Release снова. |
| В логе Release `Секрет ED25519_PRIVATE_KEY не задан` | Добавь секрет (раздел 6). Без него манифест без подписи, и клиенты с публичным ключом его отклонят. |
| В Studio → Обновления ошибка `в манифесте нет подписи, а public_key задан` | Манифест собран без подписи (нет секрета). Добавь секрет и пересобери релиз (Workflow → Run workflow или удали/создай тег заново). |
| `не удалось получить манифест: HTTP Error 404` | Опечатка в логине/репозитории/URL, релиз ещё не опубликован, либо репозиторий Private. Проверь ссылку манифеста в браузере (должен открываться JSON). |
| Ссылка `releases/latest/download/update-manifest.json` ведёт на старую версию | Опубликуй более новый релиз (не Draft) и подожди пару минут (CDN GitHub кэшируется). |
| `git push` просит пароль и отклоняет | Нужен Personal Access Token или SSH (раздел 4). |
| `fatal: not a git repository` | Ты не в папке проекта: `cd ~/cs2-nade-sheet`. |
| Windows SmartScreen ругается на `.exe` | Архив не подписан сертификатом Microsoft: «Подробнее» → «Выполнить в любом случае». Для публикации можно позже добавить подпись кода (не обязательно). |
| Хочу добавить лицензию | Лицензия в проекте пока не выбрана. Создай файл `LICENSE` на GitHub (Add file → Create new file → в поле имени `LICENSE` появится шаблон Choose a license template) или вручную и упомяни её в README. |
| Нужно сделать репозиторий Private | Settings → General → Danger Zone → Change visibility. Но тогда публичные ссылки на релизы и обновления перестанут работать без токена. |

---

## 12. Короткий чек-лист

- [ ] `git config --global user.name` и `user.email` заданы.
- [ ] На GitHub создан **пустой Public**-репозиторий `cs2-nade-sheet` без README/.gitignore/license.
- [ ] `git push -u origin main` прошёл успешно (токен или SSH).
- [ ] В репозитории нет `keys/`, `dist/`, `data/config.json`, `data/favorites.json`, `data/custom_lineups.json`.
- [ ] В Settings → Secrets and variables → Actions добавлен секрет `ED25519_PRIVATE_KEY`.
- [ ] `git push origin v2.0.0` → workflow **Release** зелёный, в Releases лежит `v2.0.0` с 5 файлами.
- [ ] Ссылка `https://github.com/ЛОГИН/cs2-nade-sheet/releases/latest/download/update-manifest.json` открывается в браузере как JSON.
- [ ] В Studio → Обновления вставлен URL манифеста и публичный ключ из `nade_sheet_public_key.txt` — проверка обновлений работает.
- [ ] Друзьям дан адрес `https://github.com/ЛОГИН/cs2-nade-sheet/releases/latest` (или Releases-страница).
