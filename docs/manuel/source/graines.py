# Donnees INVENTEES pour le manuel de formation. Rejouable.
from core.models import ContactInstitution, Crisis, Institution, InstitutionType, User

def compte(email, type_, prenom, nom, institution=None, **plus):
    u = User.objects.filter(username=email).first()
    if u is None:
        u = User.objects.create_user(username=email, email=email, type=type_, first_name=prenom, last_name=nom, **plus)
    u.set_password("Manuel-2026-exemple"); u.enabled = True
    if institution is not None:
        u.institution = institution
    u.save()
    if institution is not None:
        ContactInstitution.objects.get_or_create(institution=institution, utilisateur=u, defaults={"actif": True})
    return u

t_mairie, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})
t_aasc = InstitutionType.objects.filter(code__iexact="aasc").first() or InstitutionType.objects.create(code="aasc", libelle="Association agréée de sécurité civile")
mairie, _ = Institution.objects.get_or_create(nom="Mairie de Saint-Exemple", defaults={"type": t_mairie, "commune_code": "42186"})
asso, _ = Institution.objects.get_or_create(nom="Secouristes du Gier (exemple)", defaults={"type": t_aasc})

compte("maire@saint-exemple.exemple", "AUT_LOCALE", "Claire", "Fontaine", mairie)
compte("standard@saint-exemple.exemple", "AUT_LOCALE", "Karim", "Besson", mairie)
compte("presidente@secouristes.exemple", "AUT_LOCALE", "Nadia", "Roche", asso)
compte("benevole@secouristes.exemple", "UTIL_SIMPLE", "Lucas", "Martel")
compte("habitante@courriel.exemple", "UTIL_SIMPLE", "Jeanne", "Perrin")

crise = Crisis.objects.filter(name="Crue du Gier — exercice").first() or Crisis.objects.create(
    name="Crue du Gier — exercice", type="INONDATION", location="POINT (4.617 45.529)", essai=True,
    description="Exercice de formation : montée des eaux du Gier après un épisode cévenol.")
print("types de compte:", sorted(set(User.objects.values_list("type", flat=True))))
print("crise", crise.id, "| mairie", mairie.id, "| asso", asso.id)
