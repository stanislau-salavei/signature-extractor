<!--
Template for docs/release_notes/<tag>.md (remark 124). Copy it to the new file, e.g. v1.0.2.md, and fill it in.
CI (build-installer.yml) puts this file into the draft release and adds the SHA-256 line at the end.

Dialog 32 («Доступна новая версия») shows the list under «Что изменилось» / "What's changed" in the UI language:
- keep the two hidden marker lines below (HTML comments «lang:ru» and «lang:en») before the language blocks;
- keep the section headings exactly «**Что изменилось**» and «**What's changed**»;
- one change per "- " line, short and user-facing; markdown is shown as plain text;
- the «Установка» / "Installation" section and the SHA-256 line are never shown in the app.
If a block or a heading is missing, the dialog shows only the link «Все изменения на GitHub».
tests/test_release_notes.py checks every notes file after v1.0.1.
This comment block is not shown on GitHub; it can stay or be deleted.
-->
<!-- lang:ru -->
## Извлечение подписи X.Y.Z

Короткое вступление: что главное в этой версии.

**Что изменилось**
- Первое изменение.
- Второе изменение.

**Установка**
- Скачайте `SignatureExtractor-X.Y.Z-setup.exe` ниже и запустите. Права администратора не нужны, программа ставится только для вашей учётной записи.
- Нужна Windows 10 версии 1809 (64-bit) или новее.
- Установщик не подписан цифровой подписью, поэтому Windows SmartScreen может показать «Система Windows защитила ваш компьютер». Нажмите «Подробнее» → «Выполнить в любом случае».
- Контрольная сумма SHA-256 — в файле `SignatureExtractor-X.Y.Z-setup.exe.sha256` и в конце этих заметок.

Лицензия: GNU GPLv3. © 2026 Stanislau Salavei

---

<!-- lang:en -->
## Signature Extractor X.Y.Z

A short introduction: the main point of this version.

**What's changed**
- First change.
- Second change.

**Installation**
- Download `SignatureExtractor-X.Y.Z-setup.exe` below and run it. No administrator rights are needed; the program is installed for your account only.
- Requires Windows 10 version 1809 (64-bit) or later.
- The installer is not digitally signed, so Windows SmartScreen may show "Windows protected your PC". Click "More info" → "Run anyway".
- The SHA-256 checksum is in `SignatureExtractor-X.Y.Z-setup.exe.sha256` and at the end of these notes.

License: GNU GPLv3. © 2026 Stanislau Salavei
