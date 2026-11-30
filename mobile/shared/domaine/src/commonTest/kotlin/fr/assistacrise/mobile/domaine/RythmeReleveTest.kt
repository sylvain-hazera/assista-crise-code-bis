package fr.assistacrise.mobile.domaine

import kotlin.test.Test
import kotlin.test.assertEquals

class RythmeReleveTest {
    private fun minutes(tours: Int) = tours * RythmeReleve.TOUR_MS / 60_000.0

    @Test fun unTelephoneQuiDortSeReleveToutesLesCinqMinutes() =
        assertEquals(5.0, minutes(RythmeReleve.tours(enAttente = false, enDoute = false, aLEcran = false, engage = false, criseOuverte = true)))

    @Test fun engageToutesLesMinutesMemeEcranEteint() =
        assertEquals(1.0, minutes(RythmeReleve.tours(enAttente = false, enDoute = false, aLEcran = false, engage = true, criseOuverte = false)))

    @Test fun aLEcranPendantUneCriseToutesLesMinutesSinonDeux() {
        assertEquals(1.0, minutes(RythmeReleve.tours(false, false, aLEcran = true, engage = false, criseOuverte = true)))
        assertEquals(2.0, minutes(RythmeReleve.tours(false, false, aLEcran = true, engage = false, criseOuverte = false)))
    }

    @Test fun unEnvoiEnAttenteOuUnDoutePassentAvantTout() {
        assertEquals(1, RythmeReleve.tours(enAttente = true, enDoute = false, aLEcran = false, engage = false, criseOuverte = false))
        assertEquals(1, RythmeReleve.tours(enAttente = false, enDoute = true, aLEcran = false, engage = false, criseOuverte = false))
    }

    @Test fun sonnetteOuverteReleveDeSecuriteToutesLesQuinzeMinutes() {
        assertEquals(15.0, minutes(RythmeReleve.tours(false, false, aLEcran = true, engage = true, criseOuverte = true, sonnette = true)))
        assertEquals(1, RythmeReleve.tours(enAttente = true, enDoute = false, aLEcran = true, engage = true, criseOuverte = true, sonnette = true))
    }
}
