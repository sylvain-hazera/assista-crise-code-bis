package fr.assistacrise.mobile

import android.content.Context
import fr.assistacrise.mobile.lien.cleCanal
import org.json.JSONObject

/**
 * Région MeshCore par canal (01/12/2026) : gardée dans le téléphone, pour toutes les radios
 * MeshCore (un canal se reconnaît à son nom, à la casse et au « # » près). La région par défaut,
 * elle, est enregistrée dans la radio.
 */
object RegionsCanaux {
    private const val CLE = "regions-canaux"

    fun lire(contexte: Context): Map<String, String> = runCatching {
        val o = JSONObject(contexte.getSharedPreferences("radio", Context.MODE_PRIVATE).getString(CLE, "{}") ?: "{}")
        o.keys().asSequence().associateWith { o.getString(it) }
    }.getOrDefault(emptyMap())

    /** Pose (ou retire, `region` vide) la région d'un canal ; rend la table à jour. */
    fun ecrire(contexte: Context, nomCanal: String, region: String?): Map<String, String> {
        val r = region?.trim()?.removePrefix("#")?.takeIf { it.isNotEmpty() }
        val table = lire(contexte).toMutableMap()
        if (r == null) table.remove(cleCanal(nomCanal)) else table[cleCanal(nomCanal)] = r
        contexte.getSharedPreferences("radio", Context.MODE_PRIVATE).edit().putString(CLE, JSONObject(table as Map<*, *>).toString()).apply()
        return table
    }
}
