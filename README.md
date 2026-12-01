# download_bot

Telegram-бот для Raspberry Pi. Ви пишете назву фільму чи серіалу, бот шукає на кількох трекерах через [Prowlarr](https://prowlarr.com), показує результати з якістю, розміром і сідами, а за натисканням кнопки додає торент у Transmission. Файли одразу лягають у папки Plex.

## Як користуватися

| Що написати | Що буде |
|---|---|
| `Dune Part Two` | фільм; спершу 4K, потім 1080p, усередині за кількістю сідів |
| `Dune Part Two 1080p` | лише 1080p |
| `The Boys S05` або `The Boys season 5` | 5 сезон; спершу цілі сезони (📦), потім окремі серії |
| `The Boys S05E03 4k` | одна серія в 4K |
| `/status` | що зараз качається, швидкість і скільки лишилось |

Під результатами є кнопки якості (4K / 1080p / 720p / Усі) і сторінки. Коли завантаження завершиться, бот напише.

Фільми зберігаються в `/mnt/ssd/plex/films`, серіали в `/mnt/ssd/plex/tv-shows/<Назва>/Season XX`.

## Як це працює

```
Telegram → бот (Python) → Prowlarr (TPB, 1337x, YTS, EZTV; FlareSolverr для Cloudflare)
                        → Transmission RPC (download-dir = папка Plex)
                        → Plex (оновлення бібліотеки, якщо задано PLEX_TOKEN)
```

- `bot/releases.py` розбирає запит і назви релізів (роздільність, HDR/DV, кодек, джерело, сезон/серія), відкидає CAM/TS і чужі назви, прибирає дублікати й сортує.
- `bot/prowlarr.py` шукає через Prowlarr API. Якість у запит не додається, бо тоді YTS нічого не знаходить; її відбирає бот.
- `bot/downloads.py` працює з Transmission і Plex та пам'ятає, про які торенти треба повідомити (`state.json`).
- `bot/main.py` містить команди й кнопки Telegram.

## Встановлення на Pi

Prowlarr і FlareSolverr уже працюють у Docker (`~/docker/prowlarr`).

```bash
git clone git@github.com:Lantushok/download_bot.git ~/download-bot   # або git pull, якщо вже є
cd ~/download-bot
cp .env.example .env && nano .env    # TELEGRAM_TOKEN, TRANSMISSION_PASSWORD, ALLOWED_USER_IDS
./deploy/install.sh                  # venv, залежності, systemd-сервіс download-bot
```

Несекретні налаштування лежать у `deploy/pi.env`. Логи: `journalctl -u download-bot -f`.

Якщо `ALLOWED_USER_IDS` порожній, бот нікого не пускає й показує ваш Telegram ID.

## Тести

```bash
pip install -r requirements-dev.txt
python -m pytest
```

Відповідальність за те, що ви завантажуєте, лежить на вас; дотримуйтесь авторського права й законів своєї країни.
