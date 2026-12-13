# Donnees INVENTEES (13/12/2026) : droits des comptes d'exemple. Rejouable.
# - la presidente siege au bureau de l'association (campagnes de disponibilite) ;
# - la maire de Saint-Exemple et l'agent de Val-Fictif sont contacts principaux (referents Platexco).
from core.models import ContactInstitution, Institution
asso = Institution.objects.get(nom="Secouristes du Gier (exemple)")
s = Institution.objects.get(nom="Mairie de Saint-Exemple")
v = Institution.objects.get(nom="Mairie de Val-Fictif (exemple)")
# Noms et e-mails chiffres en base : filtre en Python, jamais en SQL.
def ids(inst, email):
    return [c.pk for c in ContactInstitution.objects.filter(institution=inst).select_related("utilisateur") if c.utilisateur.email == email]
n1 = ContactInstitution.objects.filter(pk__in=ids(asso, "presidente@secouristes.exemple")).update(membre_bureau=True)
n2 = ContactInstitution.objects.filter(pk__in=ids(s, "maire@saint-exemple.exemple")).update(contact_principal=True)
n3 = ContactInstitution.objects.filter(institution=v).update(contact_principal=True)
Institution.objects.filter(pk=s.pk, commune_nom__isnull=True).update(commune_nom="Saint-Exemple")
print("bureau", n1, "| principal saint-exemple", n2, "| principal val-fictif", n3)
