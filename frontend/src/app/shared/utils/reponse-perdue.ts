/**
 * Vrai quand on ne sait pas ce que le serveur a fait d'une demande : la réponse n'est pas
 * arrivée (coupure, délai dépassé) ou c'est un maillon intermédiaire qui a répondu à sa place
 * (502, 503, 504).
 *
 * À employer après un envoi qui ne doit pas partir deux fois (alerte, appel à disponibilité,
 * ordre d'évacuation) : dans ce cas l'écran ne dit pas « l'envoi a échoué », il dit qu'il ne
 * sait pas, relit l'état et laisse la personne vérifier avant de recommencer.
 */
export function reponsePerdue(erreur: unknown): boolean {
  const e = erreur as { status?: unknown; name?: unknown } | null | undefined;
  if (e?.name === 'TimeoutError') return true;
  return e?.status === 0 || e?.status === 502 || e?.status === 503 || e?.status === 504;
}
