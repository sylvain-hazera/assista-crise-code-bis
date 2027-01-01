"""Où tourne ce processus : au central, ou sur un satellite ?

`INSTANCE_SATELLITE_LOCALE` ne suffit pas : les services de synchronisation d'un satellite
tournent exprès sans lui (ils ne doivent pas peupler la file sortante). Ils se prenaient donc
pour le central : à chaque crise reçue, ils demandaient un chargement d'adresses à une file de
tâches qu'un satellite n'a pas, et attendaient vingt secondes (01/01/2027, BURDIGALA).
`SATELLITE_ID` n'est défini que sur un satellite."""


def sur_satellite() -> bool:
    from django.conf import settings
    return bool(getattr(settings, "INSTANCE_SATELLITE_LOCALE", False) or getattr(settings, "SATELLITE_ID", ""))
