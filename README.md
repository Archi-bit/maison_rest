# MAISON Restaurant

Учебный backend ресторана на Python 3.12+, Django 5.2, Django REST Framework
и PostgreSQL 16. Simple JWT отвечает за токены сотрудников, drf-spectacular —
за OpenAPI и Swagger UI. Docker Compose запускает PostgreSQL, Gunicorn и Nginx.
Гость может посмотреть меню, собрать корзину и подать заявку на бронирование.
Сотрудники ведут смены, назначают официантов, принимают заказы, готовят и подают
блюда. Владелец и администратор регистрируют оплату, закрывают смены и выгружают
отчёты в CSV.

## Переменные окружения

Из корня проекта скопируйте пример, если `backend/.env` ещё не существует:

```bash
cp backend/.env.example backend/.env
```

В `backend/.env` замените `SECRET_KEY` и `DB_PASSWORD` собственными значениями.
Ключ можно сгенерировать командой:

```bash
python3 -c 'import secrets; print(secrets.token_urlsafe(64))'
```

Файл `.env` исключён из Git и Docker-образа. Не публикуйте его.
Django автоматически загружает `backend/.env`, в том числе при запуске
`manage.py` без Docker. Уже заданные переменные окружения имеют приоритет.
`DEBUG=True` можно использовать при запуске `runserver` без Docker. По умолчанию
Django использует `False`, и Compose всегда запускает Backend с `DEBUG=False`.
`ALLOWED_HOSTS` — список разрешённых хостов через запятую, без схемы и порта.
`CORS_ALLOWED_ORIGINS` — разрешённые адреса frontend через запятую, включая схему и
порт, например `http://localhost:5173`. По умолчанию список пуст. Для разрешённых
адресов API принимает `X-Cart-Token` и открывает JavaScript заголовки ответа
`X-Cart-Token` и `Content-Disposition`.
`SECRET_KEY` и `DB_PASSWORD` обязательны. Для локального PostgreSQL проверьте
`DB_NAME`, `DB_USER`, `DB_HOST` и `DB_PORT`. Значения по умолчанию для остальных
настроек и пример параметров SMTP есть в [backend/.env.example](backend/.env.example).

## Запуск через Docker Compose

Нужны Docker Engine и Docker Compose. Выполняйте команды из корня проекта:

```bash
docker compose --env-file backend/.env config --quiet
docker compose --env-file backend/.env up --build -d
docker compose --env-file backend/.env ps
docker compose --env-file backend/.env logs --tail=100 backend db nginx
```

Всегда передавайте `--env-file backend/.env`: Compose использует его для настроек
PostgreSQL, а Backend получает окружение из этого же файла. В контейнере Backend
`DB_HOST` и `DB_PORT` переопределены на `db:5432`. На хосте публикуется только порт
Nginx. Значение `HTTP_BIND` по умолчанию — `127.0.0.1:80`.

Backend ждёт готовности PostgreSQL, применяет миграции, выполняет `collectstatic`
и запускает Gunicorn. Nginx запускается после проверки порта Gunicorn, затем
проксирует запросы и раздаёт `/static/` из
тома `static_files` и `/media/` из тома `media_files`. Локальный адрес —
`http://127.0.0.1`. Тома доступны Nginx только для чтения.

Данные PostgreSQL сохраняются в именованном томе `postgres_data`.
Обычная остановка сохраняет данные:

```bash
docker compose --env-file backend/.env down
```

Не добавляйте `-v`, если хотите сохранить базу. `DB_NAME`, `DB_USER` и `DB_PASSWORD`
инициализируют PostgreSQL при первом запуске с пустым томом. Правка `.env` сама по
себе не меняет пользователей или пароли в уже созданной базе.

## Развёртывание на Ubuntu Server (AWS EC2)

1. На подготовленном сервере установите Git (`sudo apt update` и
   `sudo apt install git`), затем установите Docker Engine и Compose Plugin из
   официального apt-репозитория по [инструкции Docker][docker-ubuntu]. Проверьте
   `docker version` и `docker compose version`. Если пользователь работает с
   Docker через `sudo`, используйте `sudo docker` в командах ниже.
2. В [группе безопасности EC2][ec2-security-group] разрешите SSH (`22/TCP`)
   с административного IP и HTTP (`80/TCP`) с адресов, которым нужен пробный
   доступ. До настройки HTTPS используйте HTTP для проверки на тестовых данных.
3. Клонируйте из GitHub **репозиторий учебного проекта**:

   ```bash
   git clone 'URL_УЧЕБНОГО_РЕПОЗИТОРИЯ' maison
   cd maison
   cp backend/.env.example backend/.env
   chmod 600 backend/.env
   ```

4. Заполните `backend/.env` на сервере:

   | Переменная | Значение |
   | --- | --- |
   | `SECRET_KEY` | Новый случайный ключ для сервера |
   | `DEBUG` | `False` |
   | `ALLOWED_HOSTS` | Реальный публичный IP EC2 без `http://` и порта. Добавьте `127.0.0.1` для проверок с самого сервера |
   | `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Имя базы, пользователь и новый случайный пароль PostgreSQL |
   | `CORS_ALLOWED_ORIGINS` | Адреса frontend со схемой и портом через запятую. Если frontend ещё нет, оставьте пустым |
   | `HTTP_BIND` | `0.0.0.0:80` для внешнего доступа |

5. Из корня проекта выполните команды из разделов «Запуск через Docker Compose»
   и «Проверки и команды Django». С компьютера с разрешённым доступом откройте
   `http://<IP-EC2>/api/v1/health/`. Страница `/admin/login/` должна открываться
   со стилями Django. Маршрут `/media/` отдаёт существующие файлы из `media_files`.
   У модели `Dish` пока нет поля изображения, поэтому загрузки через каталог нет.

Для перезапуска Backend и обновления версии используйте команды из корня проекта:

```bash
# Перезапуск текущей версии
docker compose --env-file backend/.env restart backend

# Обновление. Сделайте резервную копию PostgreSQL и медиа перед обновлением.
git pull --ff-only
docker compose --env-file backend/.env config --quiet
docker compose --env-file backend/.env up --build -d
docker compose --env-file backend/.env exec nginx nginx -t
docker compose --env-file backend/.env restart nginx
docker compose --env-file backend/.env logs --tail=100 backend db nginx
```

При изменении `.env` примените `docker compose --env-file backend/.env up -d`.

[docker-ubuntu]: https://docs.docker.com/engine/install/ubuntu/
[ec2-security-group]: https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/security-group-rules-reference.html

## HTTPS на тестовом EC2

Тестовые адреса — `https://maison-rest.duckdns.org/api/v1/health/` и
`https://maison-rest.duckdns.org/api/swagger/`. Для HTTPS запускайте Compose с
`-f docker-compose.yml -f docker-compose.https.yml` из `/home/ubuntu/maison-test`.
Задайте в серверном `backend/.env` `HTTPS_BIND=0.0.0.0:443`, добавьте
`maison-rest.duckdns.org` в `ALLOWED_HOSTS` и задайте
`CSRF_TRUSTED_ORIGINS=https://maison-rest.duckdns.org`. Включите `HTTPS_ENABLED=True`
для безопасных cookie и доверия заголовку схемы от Nginx.

При первой настройке проверьте DNS и HTTP снаружи EC2. Установите `certbot` из
репозитория Ubuntu и создайте `/var/www/maison-acme`, `/etc/letsencrypt` и
`/etc/maison-test/nginx`. Запустите Nginx с обоими файлами Compose. До выпуска
сертификата каталог `/etc/maison-test/nginx` должен быть пуст. Выпустите сертификат
через `sudo certbot certonly --webroot -w /var/www/maison-acme -d maison-rest.duckdns.org`.
Установите `deploy/nginx/https.conf` в `/etc/maison-test/nginx/`, затем выполните
`nginx -t` и `nginx -s reload` в контейнере `nginx`. После внешней проверки HTTPS
установите туда же `deploy/nginx/redirect.conf` и повторите проверку и перезагрузку.
На порту 80 маршрут `/.well-known/acme-challenge/` остаётся доступен для продления.

Установите `deploy/reload-nginx.sh` с правами `0755` в
`/etc/letsencrypt/renewal-hooks/deploy/maison-test-nginx`. Для тестового проекта
Compose используется имя `maison-test`. Включите `sudo systemctl enable --now certbot.timer`
и проверьте продление командой
`sudo certbot renew --cert-name maison-rest.duckdns.org --dry-run --run-deploy-hooks`.

После остановки и нового запуска EC2 автоматически назначенный IPv4 может измениться.
Если нужен автоматический DuckDNS, используйте однократный сервис systemd с таймером
при загрузке и каждые пять минут. Храните токен в отдельном файле `root:root` с правами
`0600` и передавайте сервису через `LoadCredential`. Скрипт может получать текущий
публичный IPv4 через IMDSv2 и отправлять его по HTTPS в [DuckDNS API][duckdns-api].
В журнал записывайте только результат `OK` или ошибку. Токен и URL запроса не должны
попадать в журнал, аргументы процесса или Git.

[duckdns-api]: https://www.duckdns.org/spec.jsp

## Резервные копии PostgreSQL

Выполняйте команды из корня проекта с запущенным сервисом `db`. Для
стандартного локального проекта Compose используйте имя `maison`. Если
запускали свой проект с `-p`, укажите это имя в `COMPOSE_PROJECT_NAME`.

```bash
export COMPOSE_PROJECT_NAME=maison
./deploy/backup-db.sh
find backups -maxdepth 1 -type f -name 'maison-db-*.dump' -printf '%f %s байт\n' | sort
```

Скрипт копирует схему и данные всей базы сервиса `db` в архив PostgreSQL
custom. Имя содержит дату и время UTC. Каталог `backups/` имеет права
`0700`, архивы — `0600`. Каталог исключён из Git. Скрипт публикует файл
после успешного `pg_dump` и полного чтения архива командой `pg_restore`.
После публикации он удаляет только обычные файлы со своим шаблоном имени,
достигшие возраста семи суток. При ошибке создания или проверки архива
ротация пропускается.

Введите путь из вывода скрипта и проверьте архив:

```bash
read -r -p 'Путь к архиву: ' archive
docker compose --env-file backend/.env exec -T db \
  pg_restore --format=custom --list < "$archive"
docker compose --env-file backend/.env exec -T db \
  pg_restore --format=custom --file=/dev/null < "$archive"
./deploy/restore-db.sh "$archive"
```

`--list` показывает оглавление. `--file=/dev/null` также читает содержимое
архива. Для восстановления используйте архивы из доверенного источника.
Скрипт каждый раз создаёт новую базу `maison_restore_…` в том же PostgreSQL
и печатает её имя. Восстановление выполняется одной транзакцией. Если оно
прервётся после создания базы, тестовая база останется для диагностики.
При проверке Django укажите имя тестовой базы только для одной команды:

```bash
read -r -p 'Имя восстановленной базы: ' test_db
docker compose --env-file backend/.env exec -T -e DB_NAME="$test_db" backend \
  python manage.py shell -c 'from apps.catalog.models import Dish; print(Dish.objects.count())'
```

Архивы в `backups/` и том PostgreSQL находятся на одном хосте. Потеря хоста
или диска может уничтожить обе копии. Дамп одной базы охватывает объекты и
данные приложений, а файлы из `media_files`, настройки и общие роли кластера
хранятся отдельно.

### Ежедневное копирование на учебном EC2

После восстановления SSH и проверки работающего развёртывания передайте
скрипты из локального корня проекта:

```bash
ssh maison-test 'mkdir -p /home/ubuntu/maison-test/deploy'
scp deploy/backup-db.sh deploy/restore-db.sh maison-test:/home/ubuntu/maison-test/deploy/
ssh maison-test
```

На сервере под учётной записью `ubuntu`:

```bash
cd /home/ubuntu/maison-test
chmod 755 deploy/backup-db.sh deploy/restore-db.sh
stat -c '%a %n' deploy/backup-db.sh deploy/restore-db.sh
if ! git check-ignore -q backups/example.dump; then
  printf '\n/backups/\n' >> .git/info/exclude
fi
export COMPOSE_PROJECT_NAME=maison-test
docker compose --env-file backend/.env -f docker-compose.yml -f docker-compose.https.yml ps
git check-ignore -q backups/example.dump && ./deploy/backup-db.sh
stat -c '%a %n' backups
archive=$(find backups -maxdepth 1 -type f -name 'maison-db-*.dump' | sort | tail -n 1)
docker compose --env-file backend/.env exec -T db pg_restore --list < "$archive"
./deploy/restore-db.sh "$archive"
docker compose --env-file backend/.env -f docker-compose.yml -f docker-compose.https.yml \
  exec -T backend python manage.py check
docker compose --env-file backend/.env -f docker-compose.yml -f docker-compose.https.yml \
  exec -T nginx nginx -t
```

Выполните `crontab -e` под той же учётной записью с доступом к Docker.
Добавьте или замените существующую строку для `backup-db.sh`, чтобы
задание выполнялось раз в сутки в 03:00 по часовому поясу сервера:

```cron
0 3 * * * umask 077 && PATH=/usr/bin:/bin COMPOSE_PROJECT_NAME=maison-test /home/ubuntu/maison-test/deploy/backup-db.sh >> /home/ubuntu/maison-test/backups/backup.log 2>&1
```

```bash
systemctl is-active cron
crontab -l | awk '/^[[:space:]]*#/ {next} /\/home\/ubuntu\/maison-test\/deploy\/backup-db\.sh/ {print; count++} END {exit count != 1}'
tail -n 50 /home/ubuntu/maison-test/backups/backup.log
for route in api/v1/health/ api/swagger/ api/v1/catalog/categories/ api/v1/catalog/dishes/ api/v1/reservations/tables/; do
  curl -fsS -o /dev/null -w "%{http_code} $route\n" "https://maison-rest.duckdns.org/$route"
done
```

Лог появится при первом запуске задания. Он содержит время начала,
результат и список удалённых архивов. Для локального cron используйте ту же
строку с абсолютным путём к локальной копии проекта и именем её проекта Compose.

## Проверки и команды Django

Чтобы запускать тесты из терминала через локальный Python, можно поднять только
PostgreSQL в Docker. Укажите `DB_HOST=127.0.0.1` и свободный порт в `DB_PORT`
в файле `backend/.env`, например `55432`. Из корня проекта выполните:

```bash
docker compose -p maison-local-test --env-file backend/.env \
  -f docker-compose.yml -f docker-compose.local-db.yml up -d --wait db &&
(cd backend && ../.venv/bin/python manage.py test --verbosity 2)
```

Проект Compose `maison-local-test` использует свой том PostgreSQL. Порт БД
доступен через `127.0.0.1`. Django создаёт базу `test_<DB_NAME>` на время прогона.

Для проверок в локальном Compose:

```bash
docker compose --env-file backend/.env exec backend python manage.py check
docker compose --env-file backend/.env exec backend python manage.py test --verbosity 2
docker compose --env-file backend/.env exec backend python manage.py makemigrations --check --dry-run
docker compose --env-file backend/.env exec backend python manage.py spectacular --validate --fail-on-warn --file /tmp/maison-openapi.yaml
docker compose --env-file backend/.env exec backend python manage.py migrate
docker compose --env-file backend/.env exec backend python manage.py collectstatic --noinput
docker compose --env-file backend/.env exec backend python manage.py createsuperuser
docker compose --env-file backend/.env exec backend python manage.py shell -c 'from django.db import connection; connection.ensure_connection(); print(connection.vendor)'
docker compose --env-file backend/.env exec nginx nginx -t
curl -f http://127.0.0.1/health/
curl -f -H 'Accept: application/json' http://127.0.0.1/api/v1/health/
```

Оба проверочных URL возвращают `{"status": "ok", "project": "MAISON Restaurant"}`.
Они проверяют HTTP-маршрутизацию, а не состояние базы; подключение проверяет
отдельная команда `connection.ensure_connection()` выше.
GitHub Actions выполняет проверки Django, миграции, тесты и валидацию OpenAPI
с отдельным PostgreSQL 16 при push и pull request.

Админка доступна на `/admin/`, вход для интерфейса DRF — на `/api-auth/login/`.
Для API по умолчанию включены `JWTAuthentication` и `IsAuthenticated`.
Защищённые API принимают `Authorization: Bearer <access>`; сессия Django Admin
и Basic Authentication не заменяют JWT. Для ограничения ролей используется
`staff.permissions.IsEmployee` с явно заданными `allowed_employee_roles`.
Проверочный маршрут `/api/v1/health/` открыт всем и поддерживает GET и OPTIONS.
Базовый адрес REST API при запуске через Compose — `http://127.0.0.1/api/v1/`.
Без Docker `runserver` по умолчанию использует порт `8000`.
Маршруты подключены в `backend/config/urls.py`. Для локального Django базовый URL
составляет `http://127.0.0.1:8000/api/v1/`.

Swagger UI доступен по `/api/swagger/`, схема OpenAPI — по `/api/schema/`.
Публичные операции включают каталог, корзину, справочник столов, создание заявки
на бронь, health, документацию, вход, обновление токена и восстановление пароля.
Файлы интерфейса собирает `collectstatic` и раздаёт Nginx, поэтому для Swagger
не нужен внешний CDN.

## Каталог

| Метод и URL | Запрос | Ответ `200` |
| --- | --- | --- |
| `GET /api/v1/catalog/categories/` | Без параметров | Массив `{id, name}` |
| `GET /api/v1/catalog/dishes/` | Необязательные `search`, `category_id` | Массив `{id, name, price, category_id, kitchen_station}` |
| `GET /api/v1/catalog/dishes/{dish_id}/` | ID блюда | Объект блюда с теми же полями |

`search` ищет по части названия без учёта регистра. `category_id` — положительное
целое. Фильтры можно совмещать. Списки возвращаются целиком. API показывает блюда
с `is_available=True`. Пример ответа на `GET /api/v1/catalog/dishes/?category_id=1`

```json
[{"id": 7, "name": "Томатный суп", "price": "125.50", "category_id": 1, "kitchen_station": "hot"}]
```

У блюда без категории `category_id` равен `null`. Запрос отдельного блюда
возвращает `404`, если блюда нет или оно недоступно. Блюда и категории
редактируются в Django Admin.

## Бронирования

| Метод и URL | Доступ | Успешный ответ |
| --- | --- | --- |
| `GET /api/v1/reservations/tables/` | Публичный | `200`, список `{id, number, capacity}` |
| `POST /api/v1/reservations/` | Публичный | `201`, заявка в статусе `pending` |
| `GET /api/v1/reservations/` | Владелец, администратор | `200`, список заявок в порядке времени начала |
| `POST /api/v1/reservations/{reservation_id}/confirm/` | Владелец, администратор | `200`, бронь в статусе `confirmed` |
| `POST /api/v1/reservations/{reservation_id}/seat/` | Владелец, администратор | `200`, бронь в статусе `seated` |
| `POST /api/v1/reservations/{reservation_id}/cancel/` | Владелец, администратор | `200`, бронь в статусе `cancelled` |

Пример JSON для заявки. Подставьте ID стола и будущий интервал.

```json
{
  "table_id": 12,
  "guest_name": "Гость",
  "party_size": 2,
  "starts_at": "2027-01-15T18:00:00+06:00",
  "ends_at": "2027-01-15T19:30:00+06:00"
}
```

Все пять полей обязательны. Размер группы должен быть положительным и помещаться
за столом, если вместимость известна. API возвращает эти поля и `id`, `status`,
`shift_id`. `shift_id` равен `null` до посадки. Справочник содержит данные столов,
а доступность проверяется при подаче заявки и повторно при подтверждении.

`pending` означает, что заявка ожидает подтверждения. `confirmed` закрепляет
временной интервал за бронью. Ожидающие заявки могут пересекаться, но в одном
интервале подтвердится только одна. Интервал включает начало и исключает конец.
Посадка доступна в этот интервал при открытой смене и свободном столе. Сервер
использует действующее назначение либо выбирает наименее загруженного официанта.
При действующей подтверждённой брони заказ для новых гостей создаётся после
посадки. Гости, которые уже заняли стол, могут продолжать обслуживание.
Если интервал уже начался, для подтверждения на столе не должно быть активных заказов.

`completed` устанавливается после завершения последнего заказа стола. Отменить
можно ожидающую или подтверждённую бронь, а также занятую бронь без действующих
заказов. Отмена после посадки освобождает стол. Для действий `confirm`, `seat`
и `cancel` тело запроса не требуется. Конфликт интервала, состояния или назначения
возвращает `409`.

## Сотрудники

Роли в `EmployeeProfile` — `owner` (владелец), `admin` (администратор),
`waiter` (официант) и `cook` (повар). Все роли могут читать собственный профиль.
При каждом запросе с JWT сервер проверяет активность учётной записи и роль из базы.

Учётными записями и флагами `is_staff`, `is_superuser` и `is_active` в Django Admin
управляет суперпользователь. Профили сотрудников назначают и редактируют
пользователи с доступом к Django Admin и соответствующими разрешениями
`staff.add_employeeprofile` и `staff.change_employeeprofile`. Назначить себе профиль
или изменить свою роль через Django Admin нельзя. Роль ресторана сама по себе
не даёт доступа к Django Admin.

При создании учётной записи и редактировании учётной записи с профилем сотрудника
обязательны имя, фамилия и email. Логин и email проверяются
на дубликаты без учёта регистра. Если у существующих учётных записей совпадает
email, восстановление по этому адресу станет доступно после исправления данных
в Django Admin.

| Метод и URL | Что передать | Успешный ответ |
| --- | --- | --- |
| `POST /api/v1/staff/login/` | JSON с полями `username` и `password` | `access` и `refresh` |
| `POST /api/v1/staff/token/refresh/` | JSON с полем `refresh` | Новый `access` |
| `GET /api/v1/staff/me/` | Заголовок `Authorization: Bearer <access>` | `id` профиля, `first_name`, `last_name`, `username` и `role` |
| `POST /api/v1/staff/password-reset/` | JSON с полем `email` | `200` с общим сообщением для любого корректного email |
| `POST /api/v1/staff/password-reset/confirm/` | JSON с `uid`, `token`, `new_password` и `new_password_confirm` | `200` после смены пароля |

Срок действия access-токена — 5 минут, refresh-токена — 24 часа. Чтобы проверить
профиль в Swagger UI, получите токены через `login`, нажмите **Authorize** и вставьте
значение `access` в поле `jwtAuth`. Смена пароля аннулирует ранее выданные access- и
refresh-токены. Когда проверка по паролю включается впервые, сотрудникам со старой
парой JWT потребуется войти заново.

### Восстановление пароля

Письмо получает активный сотрудник с паролем и уникальным email. Ссылка действует
один час по умолчанию (`PASSWORD_RESET_TIMEOUT` задаётся в секундах). После смены
пароля ссылка становится недействительной. Frontend читает `uid` и `token` из
фрагмента `#uid=…&token=…` и отправляет их вместе с паролями в маршрут подтверждения.
Оба маршрута доступны без JWT. Ошибки полей, истёкшая или использованная ссылка
дают `400`. При исчерпании лимита IP API возвращает `429` и `Retry-After`.

При `DEBUG=True` Django по умолчанию выводит письмо в консоль Backend.
В `.env.example` консольный backend указан явно для локального Compose. При
`DEBUG=False` без `EMAIL_BACKEND` письма не доставляются. Для SMTP задайте в
`backend/.env` `EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend`, адрес
сервера и порт, учётные данные, один из режимов TLS или SSL и `DEFAULT_FROM_EMAIL`.
`FRONTEND_PASSWORD_RESET_URL` при SMTP должен содержать полный HTTPS-адрес страницы
восстановления. Локальный адрес по умолчанию — `http://localhost:5173/reset-password`.

Лимиты на один IP составляют 5 запросов ссылки и 20 подтверждений в час. Повторные
запросы на один email в течение 5 минут возвращают обычный ответ без нового письма.
Compose задаёт `DRF_NUM_PROXIES=1` для своего Nginx. Для прямого доступа значение
по умолчанию — `0`. Кеш лимитов общий для процессов одного контейнера. При
необходимости каталог задаётся через `PASSWORD_RESET_CACHE_DIR`.

## Рабочие смены

Для всех операций передайте `Authorization: Bearer <access>`. Активные
сотрудники могут читать данные текущей смены.
Открытие смены, добавление участников и назначение столов доступны владельцу
и администратору.

| Метод и URL | Тело запроса | Успешный ответ |
| --- | --- | --- |
| `POST /api/v1/shifts/` | Пустое | `201` со сменой |
| `GET /api/v1/shifts/current/` | — | `200` с открытой сменой |
| `POST /api/v1/shifts/current/close/` | `{"shift_id": 1}` | `200` с закрытой сменой |
| `GET /api/v1/shifts/{shift_id}/` | — | `200` с закрытой сменой |
| `GET /api/v1/shifts/current/employees/` | — | `200` со списком участников |
| `POST /api/v1/shifts/current/employees/` | `{"employee_id": 1}` | `201` с участником |
| `GET /api/v1/shifts/current/table-assignments/` | — | `200` со списком назначений, для официанта — только его столы |
| `POST /api/v1/shifts/current/table-assignments/` | `{"table_id": 1, "waiter_id": 2}` | `201` с назначением |

`employee_id` и `waiter_id` — идентификаторы профилей `EmployeeProfile`.
Столы добавляются в Django Admin по уникальному номеру. В списке столов
виден их ID для поля `table_id`. При назначении официант должен быть активен
и числиться в открытой смене. Один официант может отвечать за несколько столов.
При последующей деактивации сотрудника его участие и назначения сохраняются.

Для корректных запросов к `current/` отсутствие открытой смены даёт `404`.
Повторное открытие, добавление участника или закрепление стола возвращает
`409`. Некорректные входные данные дают `400`. В Django Admin записи смен,
участников и назначений доступны для просмотра и поиска. Операции записи
выполняются через API.

Закрыть смену и получить данные закрытой смены могут владелец и администратор.
Возьмите ID из `GET /api/v1/shifts/current/`. Если в смене остались действующие
заказы или занятые столы по бронированиям, сервер вернёт `409` с причиной.
Повтор запроса с ID уже закрытой смены также вернёт `409`. После закрытия
сервер сохраняет `closed_at` и `closed_by_id`, завершает действующие
назначения столов и позволяет открыть новую смену.

### Обслуживание столов

| Метод и URL | Тело запроса | Доступ и успешный ответ |
| --- | --- | --- |
| `GET /api/v1/shifts/current/my-tables/` | — | `200`, официанту — свои столы, владельцу и администратору — все назначения смены |
| `GET /api/v1/shifts/current/waiter-workload/` | — | `200`, нагрузка активных официантов для владельца и администратора |
| `POST /api/v1/shifts/current/table-assignments/auto/` | `{"table_id": 1}` | `201` с назначением для владельца и администратора |
| `PATCH /api/v1/shifts/current/table-assignments/{table_id}/` | `{"waiter_id": 2}` | `200` с обновлённым назначением для владельца и администратора |

Нагрузка — число столов, закреплённых за официантом в открытой смене.
Автоназначение выбирает активного участника смены с минимальной нагрузкой.
При равенстве выбирается меньший ID профиля. Если стол уже закреплён или
в смене нет активных официантов, автоназначение возвращает `409`.
При передаче стола меняется ответственный во всех его активных заказах
текущей смены, включая поданные заказы.

В ответе «Мои столы» есть номер, вместимость, активные заказы с позициями и
число позиций, готовых к подаче, в поле `ready_item_count`. Статус стола
`assigned` означает, что он закреплён и обслуживание ещё не началось.
`occupied` означает, что есть активный заказ или гости заняли стол по брони.
Вместимость можно указать в Django Admin. Пока поле пустое, API возвращает `null`.

## Ресторанные заказы

API принимает `Authorization: Bearer <access>`. Владельцу и администратору
доступны все заказы. Официант видит действующие заказы закреплённых за ним
столов и свои завершённые заказы. Backend связывает новый заказ с открытой
сменой и сохраняет создавшего его сотрудника как ответственного. При
завершении заказа на закреплённом столе в заказе фиксируется ответственный
официант.

| Метод и URL | Параметры | Успешный ответ |
| --- | --- | --- |
| `GET /api/v1/orders/` | `status`, `table_id`, `employee_id`, `search`, `page` | `200`, по 20 заказов на страницу |
| `POST /api/v1/orders/` | `table_id`, необязательный `comment` | `201`, новый заказ |
| `GET /api/v1/orders/{order_id}/` | Номер заказа в URL | `200`, заказ с позициями |
| `PATCH /api/v1/orders/{order_id}/` | `comment` | `200`, обновлённый заказ |
| `POST /api/v1/orders/{order_id}/items/` | `dish_id`, `quantity`, необязательный `comment` | `201`, новая позиция |
| `PATCH /api/v1/orders/{order_id}/items/{item_id}/` | `quantity` | `200`, обновлённая позиция |
| `DELETE /api/v1/orders/{order_id}/items/{item_id}/` | ID позиции в URL | `204` |

Номер заказа совпадает с его ID. Параметр `search` ищет точный номер,
а `employee_id` фильтрует по ID профиля ответственного. Ответ списка содержит
`count`, `next`, `previous`, `results`. Заказ создаётся со статусом `new`, затем
переходит через `accepted`, `preparing`, `ready`, `served` к `completed`.
`cancelled` используется для заказов, уже сохранённых с этим статусом. Статус,
сумма и связи заказа управляются сервером. Редактирование доступно в открытой
смене до оплаты или подачи.

В Django Admin доступность блюда задаётся флагом `is_available`.
При добавлении доступного блюда сервер фиксирует его текущую цену и считает
стоимость позиций и итог. Суммы в JSON передаются строками с двумя знаками
после точки. Заказы и позиции доступны в Django Admin для просмотра.

### Оплата и завершение обслуживания

| Метод и URL | Тело запроса | Доступ и успешный ответ |
| --- | --- | --- |
| `POST /api/v1/orders/{order_id}/payment/` | `{"method": "cash"}` | `201` с оплатой для владельца и администратора |
| `GET /api/v1/orders/{order_id}/payment/` | — | `200` со сведениями об оплате для владельца и администратора |
| `GET /api/v1/orders/{order_id}/payment-status/` | — | `200` со статусом `paid` или `unpaid` для сотрудников, которым доступен заказ |
| `POST /api/v1/orders/{order_id}/complete/` | Пустое | `200` с завершённым заказом для владельца, администратора или официанта закреплённого стола |

Сотрудник регистрирует уже полученную оплату. Поддерживаются `cash`
(наличные), `card` (карта) и `qr` (QR-перевод). Сумма берётся из итога
заказа. В оплате сохраняются сумма, способ, `registered_by_id` и `paid_at`.
Некорректный способ оплаты или лишнее поле в запросе дают `400`.
Если записи об оплате ещё нет, запрос её сведений возвращает `404`.
Повторная оплата, закрытый, пустой или нулевой заказ дают `409`.

После оплаты состав и стоимость заказа фиксируются. Действующие позиции
по-прежнему можно отправлять на кухню, готовить и подавать. Завершение
требует полной оплаты, подачи всех действующих позиций и открытой смены.
Сервер сохраняет время `completed_at`. После завершения последнего действующего
заказа стола сервер завершает бронь, если она есть, и снимает назначение
официанта. Нагрузка официанта уменьшается. Стол можно снова закрепить в той же
смене. Оплаты и история назначений
доступны в Django Admin для просмотра.

## Кухонная очередь

Для всех операций требуется Bearer JWT. Владелец, администратор и официант
закреплённого стола могут отправить заказ на кухню. Официант видит статусы
блюд в деталях заказа. Общая очередь и переходы приготовления доступны повару,
администратору и владельцу.

| Метод и путь | Операция |
| --- | --- |
| `POST /api/v1/orders/{order_id}/send-to-kitchen/` | Передать позиции заказа на кухню |
| `GET /api/v1/orders/kitchen/queue/` | Получить очередь, фильтры `station` и `status` |
| `GET /api/v1/orders/kitchen/queue/{item_id}/` | Получить позицию очереди |
| `POST /api/v1/orders/kitchen/queue/{item_id}/start/` | Перевести позицию из `pending` в `cooking` |
| `POST /api/v1/orders/kitchen/queue/{item_id}/ready/` | Перевести позицию из `cooking` в `ready` |
| `GET /api/v1/orders/ready-items/` | Получить готовые позиции. Официант видит свои столы, владелец и администратор видят всю открытую смену |
| `POST /api/v1/orders/{order_id}/items/{item_id}/serve/` | Официант закреплённого стола отмечает позицию поданной и получает время `served_at` |

Очередь отсортирована по времени поступления. Позиции в ней относятся к
действующим заказам открытой смены. Повторная отправка добавляет только новые
позиции, а ранее переданные сохраняют время поступления. Можно менять количество
или удалять позицию, пока она ожидает начала приготовления. Заказ получает статус
`ready`, когда все его активные позиции готовы, в том числе блюда, добавленные
после первой отправки. Для передачи таких блюд повторите отправку заказа.
Готовая позиция переходит в `served` один раз. После подачи всех активных
позиций заказ получает статус `served` и остаётся активным до завершения.
Значения статуса позиции: `pending`, `cooking`, `ready`, `served`, `cancelled`.
Сохранённые `cancelled`-позиции исключаются из кухни, суммы новой оплаты и
отчёта по продажам блюд.

Станция задаётся в карточке блюда в Django Admin. Доступны `hot` (горячий цех),
`cold` (холодный цех), `bar` (бар) и `desserts` (десерты). Для существующих блюд
миграция устанавливает `hot`. Очередь использует текущую станцию из карточки
блюда, поэтому её изменение влияет и на ранее отправленные позиции.
В админке позиций можно просматривать и фильтровать статусы приготовления.

## Аналитика ресторана

Владелец и администратор передают `Authorization: Bearer <access>`.
Все маршруты аналитики используют префикс `/api/v1/analytics/`.

| Метод и путь после префикса | Показатели |
| --- | --- |
| `GET summary/` | Выручка, созданные, оплаченные, завершённые и отменённые заказы, средний чек, проданные единицы блюд |
| `GET dishes/` | ID, название, категория, число проданных единиц и выручка по блюду |
| `GET payment-methods/` | Название способа, количество оплат, сумма и доля выручки |
| `GET shifts/` | Время открытия и закрытия, количество заказов, число оплаченных заказов, выручка и средний чек по смене |
| `GET waiters/` | Ответственный официант, обслуженные и завершённые заказы, выручка и средний чек |
| `GET compare/` | Текущий и предыдущий периоды, разница и изменение выручки, числа оплат и среднего чека |
| `GET export/{report}/` | CSV для `summary`, `dishes`, `payment-methods`, `shifts` или `waiters` |

Параметр `period` принимает `today`, `7d` или `30d`. Все эти периоды
включают текущий календарный день. Для произвольного периода передайте
обе даты `date_from` и `date_to` в формате `YYYY-MM-DD`. Последний день
включается целиком в часовом поясе Django. Фильтр `shift_id` можно совместить
с датами. Если передать только `shift_id`, отчёт охватит всю смену.
Для сравнения по смене также укажите `period` или обе даты. Запрос без
фильтров возвращает показатели за сегодня.

Выручка, число оплат, средний чек и продажи блюд определяются по времени
оплаты. Из продаж блюд исключаются отменённые позиции. Выручка по блюду
берётся из цен в позициях заказа. `category` содержит текущее название категории
блюда или `null`. Для отчёта по блюдам можно передать
`sort=quantity` или `sort=revenue` и `limit` от 1 до 100. По умолчанию
возвращаются до 10 блюд по убыванию количества продаж.

Созданные, завершённые и отменённые заказы относятся к дате создания заказа.
У официанта учитываются его неотменённые заказы и завершённые среди них.
Финансовые суммы относятся к ответственному сотруднику из заказа.
`compare/` сравнивает выбранный период с непосредственно предшествующим
периодом той же длины. При нулевом предыдущем значении процент изменения
равен `null`. CSV повторяет показатели JSON при тех же параметрах, включает
русские заголовки и кодируется в UTF-8 с BOM. Для скачивания передайте Bearer JWT
и, при необходимости, `Accept: text/csv`. Успешный ответ содержит
`Content-Type: text/csv; charset=utf-8` и `Content-Disposition` с именем
`maison-<report>.csv`. Ответы с ошибками приходят в JSON. Например:

```bash
curl --fail -H "Authorization: Bearer $ACCESS_TOKEN" -H 'Accept: text/csv' \
  'http://127.0.0.1:8000/api/v1/analytics/export/dishes/?shift_id=1' \
  --output maison-dishes.csv
```

## Гостевая корзина

Первый запрос `POST /api/v1/cart/` без `X-Cart-Token` создаёт пустую корзину
(`201 Created`). Клиент сохраняет UUID из заголовка ответа `X-Cart-Token` и
передаёт его в следующих запросах. Токен даёт доступ к корзине: не публикуйте его.

`GET /api/v1/cart/` с этим заголовком возвращает количество товаров и общую
стоимость, например `{"total_quantity": 3, "total_price": "375.30"}`. Денежное
значение передаётся строкой; расчёт использует `Decimal` и текущие цены блюд.
`POST` с действительным токеном возвращает существующую корзину (`200 OK`).
Успешные ответы содержат `X-Cart-Token` и запрещают кеширование.

Без токена `GET` возвращает `400`. Некорректный или пустой токен возвращает `400`,
неизвестный UUID — `404`; новая корзина при этом не создаётся. `OPTIONS` также не
создаёт корзину.

Для всех операций с позициями обязателен `X-Cart-Token` существующей корзины:

| Метод и URL | JSON запроса | Результат |
| --- | --- | --- |
| `POST /api/v1/cart/items/` | `{"dish_id": 1, "quantity": 2}` | `201` для новой позиции, `200` при увеличении количества существующей |
| `PATCH /api/v1/cart/items/{id}/` | `{"quantity": 3}` | `200`, количество заменяется на указанное |
| `DELETE /api/v1/cart/items/{id}/` | Не требуется | `204`, пустое тело ответа |

`POST` и `PATCH` возвращают позицию в формате
`{"id": 1, "dish_id": 1, "quantity": 3}`. В URL используется `id` позиции, а в
теле `POST` — идентификатор блюда `dish_id`. Для актуальных итогов используйте
прежний `GET /api/v1/cart/`.

`dish_id` должен быть положительным целым числом.
Количество обязательно: целое число от 1 до 2147483647. Ошибки входных данных,
включая неизвестное блюдо и переполнение количества при повторном добавлении,
возвращают `400` с ошибками по полям. Недоступное блюдо нельзя добавить или
изменить его количество. Уже добавленную позицию можно удалить.
Несуществующая позиция и позиция чужой
корзины возвращают одинаковую ошибку `404`. Нулевое количество не удаляет товар;
для удаления нужен `DELETE`. Ошибочные запросы не создают корзины или позиции.

В `apps/cart/services.py` доступны создание корзины, проверка и поиск по токену,
получение позиций с блюдами, расчёт суммарного количества и стоимости, добавление,
изменение и удаление позиций. Позиции связаны с `catalog.Dish`; база запрещает
количество меньше 1 и повтор одного блюда в одной корзине. Корзины и позиции
зарегистрированы в Django Admin.
Операции API над позициями обновляют `Cart.updated_at`. Изменения выполняются
в транзакции с блокировкой корзины, включая первое добавление блюда.
При удалении блюда его позиции удаляются из всех корзин. Повторное добавление
удалённого блюда возвращает `400`, изменение или удаление исчезнувшей позиции — `404`.

## Сквозной сценарий для frontend

Пути в таблице дополняют базовый URL `/api/v1/`. Идентификаторы берутся из
предыдущих ответов. Для каждой внутренней операции передавайте `access` сотрудника
с подходящей ролью в `Authorization: Bearer <access>`.

| Кто | Действия |
| --- | --- |
| Гость | `GET reservations/tables/`, затем `POST reservations/` с выбранным столом и временем |
| Владелец или администратор | `POST staff/login/`, `POST shifts/`, затем `POST shifts/current/employees/` с `employee_id` каждого участника |
| Владелец или администратор | `POST reservations/{reservation_id}/confirm/`, в нужное время `POST reservations/{reservation_id}/seat/` |
| Официант | `GET shifts/current/my-tables/` и `GET catalog/dishes/`, затем `POST orders/` с `table_id`, `POST orders/{order_id}/items/` с `dish_id` и `quantity`, `POST orders/{order_id}/send-to-kitchen/` |
| Повар | `GET orders/kitchen/queue/`, для каждой позиции `POST orders/kitchen/queue/{item_id}/start/` и `POST orders/kitchen/queue/{item_id}/ready/` |
| Официант | `GET orders/ready-items/`, затем `POST orders/{order_id}/items/{item_id}/serve/` для каждой готовой позиции |
| Владелец или администратор | `POST orders/{order_id}/payment/` с `{"method": "card"}` |
| Официант, владелец или администратор | `POST orders/{order_id}/complete/`, после последнего заказа стол освобождается |
| Владелец или администратор | `POST shifts/current/close/` с `shift_id`, `GET analytics/summary/?shift_id={shift_id}` и `GET analytics/export/summary/?shift_id={shift_id}` |

Статус смены меняется с `open` на `closed`. Для обслуживания без брони владелец
или администратор может назначить официанта через `shifts/current/table-assignments/`.
Официант видит действующие заказы своих столов и историю собственных завершённых
заказов. Повар работает с кухонной очередью. Полные данные об оплате и финансовые
отчёты доступны владельцу и администратору.

Ошибки валидации `400` обычно содержат массив сообщений для каждого поля,
например `{"dish_id": ["Блюдо не найдено или недоступно."]}`. Общие ошибки имеют
поле `detail`, например `{"detail": "Заказ уже оплачен."}`. `401` означает
отсутствующий или недействительный JWT и может содержать `code` и `messages`.
`403` означает, что операция недоступна роли. `404` возвращается для отсутствующего
или скрытого по правам объекта, `405` — для неподдерживаемого HTTP-метода,
`409` — для конфликта состояния, `429` — при превышении лимита восстановления
пароля.

## Проверка CORS

В `backend/.env` задайте разрешённые адреса frontend, например:

```dotenv
CORS_ALLOWED_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
```

Схема, хост и порт должны совпадать с Origin браузера. После изменения окружения
перезапустите Backend с новыми значениями. CORS действует для `/api/`; стандартные
заголовки, `Authorization`, `Content-Type` и `X-Cart-Token` разрешены.
`X-Cart-Token` открыт для чтения через `response.headers.get("X-Cart-Token")`.
Поддерживаются `GET`, `POST`, `PATCH`,
`DELETE` и предварительные `OPTIONS`; доступность операции определяет маршрут.

При запущенном Backend проверьте предварительный запрос (для `DELETE` замените
значение `PATCH`):

```bash
curl -i -X OPTIONS http://127.0.0.1/api/v1/cart/items/1/ \
  -H 'Origin: http://localhost:5173' \
  -H 'Access-Control-Request-Method: PATCH' \
  -H 'Access-Control-Request-Headers: content-type,x-cart-token'
```

Ожидаются `200`, `Access-Control-Allow-Origin: http://localhost:5173`, `PATCH` в
`Access-Control-Allow-Methods`, `content-type` и `x-cart-token` в
`Access-Control-Allow-Headers`. `OPTIONS` не создаёт и не изменяет корзины.
Повторите с `Origin: https://unknown.example`: разрешающего заголовка
`Access-Control-Allow-Origin` быть не должно.

Для проверки реального ответа создайте корзину:

```bash
curl -i -X POST http://127.0.0.1/api/v1/cart/ \
  -H 'Origin: http://localhost:5173'
curl -i http://127.0.0.1/api/v1/cart/ \
  -H 'Origin: http://localhost:5173' \
  -H 'X-Cart-Token: <токен из предыдущего ответа>'
```

Ожидаются соответственно `201` и `200`, `X-Cart-Token` и
`Access-Control-Expose-Headers: X-Cart-Token, Content-Disposition`.
CORS управляет доступом браузера
к ответам; доступ к конкретной корзине по-прежнему определяется её токеном.

## Запуск без Docker

Нужны Python 3.12+ и работающий PostgreSQL 16. Создайте отдельную базу с локалью,
поддерживающей регистр кириллицы, например `C.UTF-8`, и пользователя с паролем.
Тестовая база наследует локаль PostgreSQL из шаблона `template1`.
Укажите подключение в `backend/.env`. Для запуска тестов пользователю Django
нужно право `CREATEDB`. Настройте `DB_HOST` и `DB_PORT` на адрес вашей базы.
SQLite не используется.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
cd backend
python manage.py check
python manage.py migrate
python manage.py createsuperuser
python manage.py showmigrations --plan
python manage.py makemigrations --check --dry-run
python manage.py test --verbosity 2
python manage.py spectacular --validate --fail-on-warn --file /tmp/maison-openapi.yaml
DEBUG=True python manage.py runserver
```

Django автоматически читает `backend/.env`. `DEBUG=True` в команде `runserver`
позволяет открыть Swagger со статикой по адресу `http://127.0.0.1:8000/api/swagger/`.
Тесты создают отдельную базу `test_<DB_NAME>` и удаляют её после прогона.
Суперпользователь открывает `/admin/`, создаёт учётную запись сотрудника и
назначает ей профиль с нужной ролью. Через `/admin/` также добавляются столы,
категории и блюда для локальных запросов.

## Структура

- `backend/config/` — настройки, маршрутизация, ASGI/WSGI, проверочные представления.
- `backend/apps/catalog/` и `backend/apps/cart/` — меню, поиск, категории и гостевая корзина.
- `backend/apps/reservations/` и `backend/apps/reservation_api/` — столы, бронирования и их REST API.
- `backend/apps/staff/` — JWT, профили, роли и восстановление пароля.
- `backend/apps/shifts/` — смены, участники, закрепления столов и нагрузка официантов.
- `backend/apps/orders/` — заказы, кухонная очередь, подача и оплата.
- `backend/apps/analytics/` — сводки и экспорт CSV.
- `backend/tests/` — проверки маршрутов, интеграции API, CORS и OpenAPI.
- `backend/Dockerfile`, `docker-compose.yml`, `nginx/` — запуск Django, PostgreSQL и Nginx по HTTP.
- `deploy/backup-db.sh`, `deploy/restore-db.sh` — копирование и тестовое восстановление PostgreSQL.
- `docs/architecture.md` — архитектура и распределение задач.
