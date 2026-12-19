"""Rattacher une passerelle MeshCore à une structure (19/12/2026).

Sans structure, une passerelle n'appartient à personne : seul un administrateur peut s'en servir
pour administrer des répéteurs. Elle prend donc la structure de qui la crée, et l'on peut
rattacher à la sienne une passerelle orpheline -- jamais celle d'autrui."""
import pytest
from rest_framework.test import APIClient

from core.models import CompagnonMeshCore, Institution, InstitutionType, UserRole


@pytest.fixture
def structures(db):
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})
    return (Institution.objects.create(nom="Mairie d'Olivier", type=itype),
            Institution.objects.create(nom="Mairie voisine", type=itype))


def _client(create_user, nom, type_, institution=None):
    u = create_user(username=f"{nom}@t.test", email=f"{nom}@t.test", type=type_, institution=institution)
    c = APIClient()
    c.force_authenticate(user=u)
    return c


def _passerelle(nom, institution=None):
    return CompagnonMeshCore.objects.create(nom=nom, connexion_type="TCP", tcp_host="10.0.0.9",
                                            tcp_port=5000, institution=institution, environment="PROD")


def test_une_passerelle_creee_prend_la_structure_de_qui_la_cree(create_user, structures):
    olivier = _client(create_user, "olivier", UserRole.LOCAL_AUTHORITY, structures[0])
    r = olivier.post("/api/compagnons-meshcore/", {"nom": "Passerelle Olivier", "connexion_type": "TCP",
                                                   "tcp_host": "10.0.0.8", "tcp_port": 5000}, format="json")
    assert r.status_code == 201, r.data
    assert CompagnonMeshCore.objects.get(nom="Passerelle Olivier").institution == structures[0]


def test_on_rattache_a_sa_structure_une_passerelle_orpheline(create_user, structures):
    olivier = _client(create_user, "olivier", UserRole.LOCAL_AUTHORITY, structures[0])
    p = _passerelle("Orpheline")
    r = olivier.patch(f"/api/compagnons-meshcore/{p.id}/", {"institution": str(structures[0].id)}, format="json")
    assert r.status_code == 200, r.data
    p.refresh_from_db()
    assert p.institution == structures[0]


def test_jamais_a_la_structure_d_un_autre_ni_la_passerelle_d_un_autre(create_user, structures):
    olivier = _client(create_user, "olivier", UserRole.LOCAL_AUTHORITY, structures[0])
    orpheline = _passerelle("Orpheline")
    assert olivier.patch(f"/api/compagnons-meshcore/{orpheline.id}/",
                         {"institution": str(structures[1].id)}, format="json").status_code == 403
    voisine = _passerelle("De la voisine", structures[1])
    assert olivier.patch(f"/api/compagnons-meshcore/{voisine.id}/",
                         {"institution": str(structures[0].id)}, format="json").status_code == 403
    assert olivier.patch(f"/api/compagnons-meshcore/{voisine.id}/",
                         {"institution": None}, format="json").status_code == 403
    voisine.refresh_from_db()
    assert voisine.institution == structures[1]


def test_l_administrateur_change_et_retire_librement(create_user, structures):
    admin = _client(create_user, "admin", UserRole.ADMINISTRATOR)
    p = _passerelle("Bureau", structures[1])
    assert admin.patch(f"/api/compagnons-meshcore/{p.id}/", {"institution": str(structures[0].id)},
                       format="json").status_code == 200
    assert admin.patch(f"/api/compagnons-meshcore/{p.id}/", {"institution": None}, format="json").status_code == 200
    p.refresh_from_db()
    assert p.institution is None
