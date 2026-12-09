web: gunicorn gearstack_core.wsgi:application --config gunicorn.conf.py
release: python manage.py migrate --noinput
