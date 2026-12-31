/** « Prénom Nom », sans les parties absentes : le serveur les retire à qui n'a pas à les voir. */
export function nomComplet(prenom?: string | null, nom?: string | null): string {
  return [prenom, nom].filter(Boolean).join(' ') || '—';
}
