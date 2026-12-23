"""App Celery -- utilisée pour l'instant uniquement par la simulation d'inondation (voir
core/tasks.py), dont le calcul (scan BAN + tests géométriques) peut dépasser largement le
timeout gunicorn sur une grande commune -- jamais exécutée en synchrone dans une requête HTTP."""
import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("assista_crise")
app.config_from_object("django.conf:settings", namespace="CELERY")
# Délai de relivraison du transport Redis (23/12/2026) : par défaut une heure, après quoi un
# message non acquitté (`acks_late`) est remis en file -- l'amorçage d'un département et les
# campagnes d'invitation, qui durent jusqu'à quatre heures, étaient exécutés deux ou trois fois.
# Plus long que la plus longue tâche (4 h). Un arrêt propre du worker remet ses messages en
# file aussitôt ; seul un arrêt brutal attend ce délai.
app.conf.broker_transport_options = {"visibility_timeout": 5 * 3600}
app.autodiscover_tasks()
