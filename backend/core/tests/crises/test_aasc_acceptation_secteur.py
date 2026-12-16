"""Une association se propose, une mairie l'accepte : thèmes, secteur, rebrassage, gestion
déléguée (15/12/2026).

Décisions de Sylvain :
- la mairie restreint les thèmes, commune par commune ; un thème ajouté ensuite repasse par
  son accord ;
- à l'acceptation, les dossiers en attente sont rebrassés en SUGGESTION, et la mairie affecte ;
- au choix de la mairie : elle régule (AFFECTATION), ou elle confie la gestion du secteur à
  l'association (GESTION), qui affecte alors elle-même ses dossiers, vers ses équipes.
"""
import pytest
from django.contrib.gis.geos import Point
from django.urls import reverse
from rest_framework.test import APIClient

from core.besoins_ecoute import besoins_a_lecoute
from core.models import (
    AffectationCompetence, Besoin, BesoinCompetence, Commune, Competence, ContactInstitution,
    Crisis, Dossier, ImplicationInstitution, Institution, InstitutionType, Request, RequestType,
    RequestTypeBesoin, Team, Zone,
)

A, B = "29027", "29111"
POINT_A, POINT_B = Point(-3.82, 48.19, srid=4326), Point(-3.70, 48.25, srid=4326)


def _type(code):
    return InstitutionType.objects.get_or_create(code=code, defaults={"libelle": code})[0]


def _compte(create_user, institution, email, type_compte):
    user = create_user(username=email, email=email, type=type_compte)
    user.institution = institution
    user.save()
    ContactInstitution.objects.create(institution=institution, utilisateur=user, actif=True)
    client = APIClient()
    client.force_authenticate(user=user)
    return user, client


@pytest.fixture
def crise(db):
    for code in (A, B):
        Commune.objects.update_or_create(code=code, defaults={"nom": f"Commune {code}", "departement_code": "29"})
    return Crisis.objects.create(name="Crue d'essai", type="INONDATION", location="POINT (-3.8 48.2)",
                                 zone_communes=[A, B])


@pytest.fixture
def themes(db):
    """Trois thèmes, chacun avec sa compétence et son type de demande."""
    resultat = {}
    for nom in ("Hébergement", "Évacuation", "Nettoyage", "Ravitaillement"):
        besoin = Besoin.objects.create(nom=f"{nom} (secteur)")
        competence = Competence.objects.create(nom=f"{nom} (secteur)")
        BesoinCompetence.objects.create(besoin=besoin, competence=competence)
        type_demande = RequestType.objects.create(type=f"{nom} (secteur)", description="")
        RequestTypeBesoin.objects.create(request_type=type_demande, besoin=besoin)
        resultat[nom] = (besoin, competence, type_demande)
    return resultat


@pytest.fixture
def mairie_a(create_user, crise):
    m = Institution.objects.create(nom="Mairie A", type=_type("MAIRIE"), commune_code=A)
    user, client = _compte(create_user, m, "maire-a@secteur.fr", "AUT_LOCALE")
    ImplicationInstitution.objects.create(crise=crise, institution=m, type_implication="IMPLIQUE",
                                          utilisateur=user, actif=True)
    return m, user, client


@pytest.fixture
def association(create_user, themes):
    # Étendue nationale : l'essai porte sur l'accord des mairies, pas sur l'étendue
    # d'intervention (core/adhesion_association.crise_dans_etendue).
    a = Institution.objects.create(nom="Casques d'essai", type=_type("aasc"), echelon_intervention="NATIONAL")
    user, client = _compte(create_user, a, "asso@secteur.fr", "SECOURS")
    equipe = Team.objects.create(name="Équipe asso", institution=a)
    equipe.competences.set([c for _, c, _ in themes.values()])
    return a, user, client, equipe


def _dossier(crise, themes, nom, commune, point, numero):
    besoin, competence, type_demande = themes[nom]
    demande = Request.objects.create(
        title=f"{nom} {numero}", location=point, first_name_request="A", last_name_request="B",
        email_request="a@t.fr", phone_request="0600000000", request_type=type_demande,
        commune_code=commune, crisis=crise)
    return Dossier.objects.create(numero=numero, crise=crise, competence=competence, besoin=besoin,
                                  demande=demande, titre=demande.title,
                                  statut=Dossier.Statut.EN_ATTENTE_AFFECTATION)


def _proposer(association, crise, themes, noms=("Hébergement", "Évacuation", "Nettoyage")):
    _, _, client, equipe = association
    reponse = client.post(reverse("crisis-proposer-aide", args=[crise.id]), {
        "themes": [str(themes[n][0].id) for n in noms], "equipes": [str(equipe.id)],
        "materiel": [{"designation": "Motopompe", "quantite": 2, "unite": "u"}]}, format="json")
    assert reponse.status_code == 201, reponse.data
    return ImplicationInstitution.objects.get(pk=reponse.data["id"])


@pytest.mark.django_db
class TestProposerEtAccepter:

    def test_proposition_avec_equipes_et_materiel(self, association, crise, themes):
        impl = _proposer(association, crise, themes)
        assert impl.statut == "EN_ATTENTE"
        assert list(impl.equipes_engagees.all()) == [association[3]]
        assert impl.materiel_engage[0]["designation"] == "Motopompe"
        assert not association[3].assigned_crises.exists()  # pas avant l'accord

    def test_on_n_engage_pas_l_equipe_d_un_autre(self, association, crise, themes, mairie_a):
        autre = Team.objects.create(name="Équipe mairie", institution=mairie_a[0])
        reponse = association[2].post(reverse("crisis-proposer-aide", args=[crise.id]), {
            "themes": [str(themes["Hébergement"][0].id)], "equipes": [str(autre.id)]}, format="json")
        assert reponse.status_code == 400

    def test_accepter_avec_deux_themes_et_un_secteur_rebrasse_en_suggestion(self, association, crise, themes, mairie_a):
        _, _, _, equipe = association
        hebergement_a = _dossier(crise, themes, "Hébergement", A, POINT_A, "D-1")
        hebergement_b = _dossier(crise, themes, "Hébergement", B, POINT_B, "D-2")
        nettoyage_a = _dossier(crise, themes, "Nettoyage", A, POINT_A, "D-3")
        impl = _proposer(association, crise, themes)
        secteur = Zone.objects.create(institution=mairie_a[0], nom="Bourg", communes=[A])

        reponse = mairie_a[2].post(reverse("implicationinstitution-valider", args=[impl.id]), {
            "themes": [str(themes["Hébergement"][0].id), str(themes["Évacuation"][0].id)],
            "mode": "AFFECTATION", "zone": str(secteur.id)}, format="json")
        assert reponse.status_code == 200, reponse.data

        impl.refresh_from_db()
        assert impl.communes == [A]
        assert impl.accords[A]["zone"] == str(secteur.id)
        assert equipe.assigned_crises.filter(pk=crise.pk).exists()
        assert AffectationCompetence.objects.filter(crise=crise, equipe=equipe).count() == 4
        for d in (hebergement_a, hebergement_b, nettoyage_a):
            d.refresh_from_db()
        assert hebergement_a.equipe_id == equipe.id
        assert hebergement_a.statut == Dossier.Statut.EN_ATTENTE_AFFECTATION  # suggéré, pas affecté
        assert hebergement_b.equipe_id is None    # commune B : pas acceptée
        assert nettoyage_a.equipe_id is None      # thème refusé par la mairie
        reglage = reponse.data["reglages"][0]
        assert reglage["commune"] == A and reglage["zone"]["nom"] == "Bourg"

    def test_un_secteur_qui_ne_vient_pas_de_la_mairie_est_refuse(self, association, crise, themes, mairie_a):
        impl = _proposer(association, crise, themes)
        etranger = Institution.objects.create(nom="Ailleurs", type=_type("MAIRIE"), commune_code=B)
        zone = Zone.objects.create(institution=etranger, nom="Pas à moi", communes=[B])
        reponse = mairie_a[2].post(reverse("implicationinstitution-valider", args=[impl.id]),
                                   {"zone": str(zone.id)}, format="json")
        assert reponse.status_code == 400

    def test_un_theme_ajoute_ensuite_attend_l_accord_de_la_mairie(self, association, crise, themes, mairie_a):
        impl = _proposer(association, crise, themes, ("Hébergement",))
        mairie_a[2].post(reverse("implicationinstitution-valider", args=[impl.id]), {}, format="json")
        ravit = themes["Ravitaillement"]
        reponse = association[2].patch(reverse("implicationinstitution-detail", args=[impl.id]), {
            "themes": [str(themes["Hébergement"][0].id), str(ravit[0].id)]}, format="json")
        assert reponse.status_code == 200, reponse.data
        assert [t["id"] for t in reponse.data["reglages"][0]["themes_en_attente"]] == [str(ravit[0].id)]
        dossier = _dossier(crise, themes, "Ravitaillement", A, POINT_A, "D-9")
        from core.views import rebrasser
        rebrasser(crise)
        dossier.refresh_from_db()
        assert dossier.equipe_id is None  # pas encore accepté

        reponse = mairie_a[2].post(reverse("implicationinstitution-regler", args=[impl.id]), {
            "themes": [str(themes["Hébergement"][0].id), str(ravit[0].id)]}, format="json")
        assert reponse.status_code == 200, reponse.data
        assert reponse.data["reglages"][0]["themes_en_attente"] == []
        dossier.refresh_from_db()
        assert dossier.equipe_id == association[3].id

    def test_l_ecoute_suit_les_communes_et_les_themes_acceptes(self, association, crise, themes, mairie_a):
        impl = _proposer(association, crise, themes, ("Hébergement", "Nettoyage"))
        mairie_a[2].post(reverse("implicationinstitution-valider", args=[impl.id]),
                         {"themes": [str(themes["Hébergement"][0].id)]}, format="json")
        assert set(besoins_a_lecoute(crise, A)) == {themes["Hébergement"][0]}
        assert set(besoins_a_lecoute(crise, B)) == set()


@pytest.mark.django_db
class TestGestionDeleguee:

    def _accepter(self, association, crise, themes, mairie_a, mode):
        impl = _proposer(association, crise, themes)
        reponse = mairie_a[2].post(reverse("implicationinstitution-valider", args=[impl.id]),
                                   {"mode": mode}, format="json")
        assert reponse.status_code == 200, reponse.data
        return impl

    def _affecter(self, client, dossier, equipe):
        return client.post(reverse("dossier-affecter-equipe", args=[dossier.id]),
                           {"equipe": str(equipe.id)}, format="json")

    def test_l_association_affecte_dans_son_secteur_vers_ses_equipes(self, association, crise, themes, mairie_a):
        impl = self._accepter(association, crise, themes, mairie_a, "GESTION")
        chez_a = _dossier(crise, themes, "Hébergement", A, POINT_A, "G-1")
        chez_b = _dossier(crise, themes, "Hébergement", B, POINT_B, "G-2")
        equipe_mairie = Team.objects.create(name="Équipe mairie", institution=mairie_a[0])
        client_asso, equipe = association[2], association[3]

        assert self._affecter(client_asso, chez_a, equipe).status_code == 200
        assert self._affecter(client_asso, chez_b, equipe).status_code == 403
        assert self._affecter(client_asso, chez_a, equipe_mairie).status_code == 403
        # La mairie garde la main, partout.
        assert self._affecter(mairie_a[2], chez_a, equipe_mairie).status_code == 200

        # Reprendre la main : elle repasse en « nous régulons ».
        mairie_a[2].post(reverse("implicationinstitution-regler", args=[impl.id]),
                         {"mode": "AFFECTATION"}, format="json")
        assert self._affecter(client_asso, chez_a, equipe).status_code == 403

    def test_en_mode_affectation_l_association_n_affecte_rien(self, association, crise, themes, mairie_a):
        self._accepter(association, crise, themes, mairie_a, "AFFECTATION")
        dossier = _dossier(crise, themes, "Hébergement", A, POINT_A, "G-3")
        assert self._affecter(association[2], dossier, association[3]).status_code == 403

    def test_une_association_etrangere_n_ouvre_pas_le_dossier(self, create_user, crise, themes, mairie_a):
        autre = Institution.objects.create(nom="Étrangère", type=_type("aasc"))
        _, client = _compte(create_user, autre, "etrangere@secteur.fr", "SECOURS")
        dossier = _dossier(crise, themes, "Hébergement", A, POINT_A, "G-4")
        assert client.get(reverse("dossier-detail", args=[dossier.id])).status_code in (403, 404)
        equipe = Team.objects.create(name="Équipe étrangère", institution=autre)
        assert self._affecter(client, dossier, equipe).status_code in (403, 404)
