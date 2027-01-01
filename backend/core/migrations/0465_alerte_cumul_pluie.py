from django.db import migrations


def ajouter(apps, schema_editor):
    """L'alerte « Fort cumul de pluie » (01/01/2027) suit le choix déjà fait pour la pluie intense :
    même état, mêmes moyens, mêmes destinataires. Rien hors de la métropole, sans prévision."""
    Regle = apps.get_model("core", "RegleAlerte")
    deja = set(Regle.objects.filter(phenomene="CUMUL_PLUIE").values_list("institution_id", "equipe_id", "portee", "environment"))
    nouvelles = []
    for r in Regle.objects.filter(phenomene="PLUIE").select_related("institution"):
        departement = r.institution.departement_code or r.institution.commune_code or ""
        if departement.startswith(("97", "98")) or (r.institution_id, r.equipe_id, r.portee, r.environment) in deja:
            continue
        nouvelles.append(Regle(
            institution_id=r.institution_id, equipe_id=r.equipe_id, portee=r.portee, environment=r.environment,
            phenomene="CUMUL_PLUIE", actif=r.actif, seuils={"alerte": 80, "exceptionnel": 150}, application=r.application,
            email=r.email, radio_si_exceptionnel=r.radio_si_exceptionnel, silence_nuit=r.silence_nuit,
            destinataires=r.destinataires, suit_modele=r.suit_modele))
    Regle.objects.bulk_create(nouvelles)


def retirer(apps, schema_editor):
    apps.get_model("core", "RegleAlerte").objects.filter(phenomene="CUMUL_PLUIE").delete()


class Migration(migrations.Migration):

    dependencies = [("core", "0464_cumuls_pluie_prevus")]

    operations = [migrations.RunPython(ajouter, retirer)]
