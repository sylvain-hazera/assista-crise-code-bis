"""Santé des sources de données (12/12/2026) : une page d'administration qui dit, source par
source, quand la copie a été relevée pour la dernière fois et si elle est encore fiable.

La supervision (alerte SourceOuvertePerimee, monitoring/prometheus/alerts.yml) prévient déjà
quand une source cesse de se rafraîchir ; il manquait de quoi voir l'ensemble d'un coup d'œil,
sans ouvrir Grafana : une vigilance figée se voit dans la journée, pas le jour où l'on en a
besoin. Lecture seule, réservée à l'administrateur de la plateforme : les motifs d'échec
peuvent nommer des adresses de services."""
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from .grafana import IsAdministrator


def _etat(source, trace, maintenant):
    if trace is None or (trace.dernier_succes is None and trace.dernier_essai is None):
        return "JAMAIS"
    if trace.dernier_succes is None or maintenant - trace.dernier_succes > source.perime_apres:
        return "PERIMEE"
    if trace.erreur:
        return "ECHEC_RECENT"  # dernier essai raté, mais la copie reste dans son délai
    return "OK"


def tableau(maintenant=None):
    from . import meteo_france, sources_ouvertes
    from .models import ReleveSourceOuverte

    maintenant = maintenant or timezone.now()
    traces = {t.source: t for t in ReleveSourceOuverte.objects.all()}
    lignes = []
    for code, source in sources_ouvertes.SOURCES.items():
        trace = traces.get(code)
        succes = trace.dernier_succes if trace else None
        lignes.append({
            "code": code,
            "libelle": source.libelle,
            "fournisseur": source.attribution,
            "en_continu": code in sources_ouvertes.SOURCES_EN_CONTINU,
            "intervalle_s": int(source.intervalle.total_seconds()),
            "perime_apres_s": int(source.perime_apres.total_seconds()),
            "dernier_succes": succes,
            "dernier_essai": trace.dernier_essai if trace else None,
            "age_s": int((maintenant - succes).total_seconds()) if succes else None,
            "lignes": trace.lignes if trace else 0,
            "erreur": trace.erreur if trace else "",
            "etat": _etat(source, trace, maintenant),
        })
    ordre = {"PERIMEE": 0, "JAMAIS": 1, "ECHEC_RECENT": 2, "OK": 3}
    lignes.sort(key=lambda l: (ordre[l["etat"]], l["libelle"]))
    echeance = meteo_france.echeance_cle()
    return {
        "genere_le": maintenant,
        "sources": lignes,
        "compte": {e: sum(1 for l in lignes if l["etat"] == e) for e in ordre},
        "cle_meteo_france_jours": round((echeance - maintenant).total_seconds() / 86400) if echeance else None,
    }


class SanteSourcesView(APIView):
    permission_classes = [IsAdministrator]

    def get(self, request):
        return Response(tableau())
