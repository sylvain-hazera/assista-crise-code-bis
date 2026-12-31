"""Ce qu'un mail d'erreur a le droit de contenir (31/12/2026).

Django joint au mail envoyé aux administrateurs les champs du formulaire en cause. Un dépôt avec
photo part en formulaire : le nom, le téléphone et l'adresse de l'habitant quittaient la
plateforme vers une boîte externe. Seuls les noms des champs restent ; la trace suffit à
corriger."""
from django.views.debug import SafeExceptionReporterFilter


class FiltreSansDonneesPersonnelles(SafeExceptionReporterFilter):
    def get_post_parameters(self, request):
        if request is None:
            return {}
        try:
            champs = request.POST.copy()
        except Exception:  # noqa: BLE001 -- un corps illisible ne doit pas empêcher le mail
            return {}
        for nom in champs:
            champs[nom] = self.cleansed_substitute
        return champs
