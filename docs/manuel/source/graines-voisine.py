# Donnees INVENTEES (13/12/2026) : une commune voisine pour Platexco, Val-Fictif. Rejouable.
from core.models import ContactInstitution, Institution, InstitutionType, User
t_mairie = InstitutionType.objects.get(code="MAIRIE")
v, _ = Institution.objects.get_or_create(nom="Mairie de Val-Fictif (exemple)", defaults={"type": t_mairie, "commune_code": "42207"})
Institution.objects.filter(pk=v.pk).update(commune_nom="Val-Fictif")
u = User.objects.filter(username="agent@val-fictif.exemple").first() or User.objects.create_user(
    username="agent@val-fictif.exemple", email="agent@val-fictif.exemple", type="AUT_LOCALE", first_name="Thomas", last_name="Exemple")
u.set_password("Manuel-2026-exemple"); u.enabled = True; u.institution = v; u.save()
ContactInstitution.objects.get_or_create(institution=v, utilisateur=u, defaults={"actif": True, "fonction": "Responsable des services techniques"})
s = Institution.objects.get(nom="Mairie de Saint-Exemple")
print("voisine", v.id, "| saint-exemple", s.commune_code, s.commune_nom)
