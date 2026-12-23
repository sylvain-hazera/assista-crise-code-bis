/**
 * Un identifiant unique (forme UUID v4), tiré sur l'appareil.
 *
 * `crypto.randomUUID()` n'existe que sur une page servie en https (ou sur localhost). Le site
 * d'un satellite est servi en http sur le réseau local : y appeler `randomUUID` lève une
 * exception, et la page qui l'appelait à sa construction restait vide. `getRandomValues`, lui,
 * est disponible partout.
 */
export function identifiantUnique(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  const octets = new Uint8Array(16);
  if (typeof crypto !== 'undefined' && typeof crypto.getRandomValues === 'function') {
    crypto.getRandomValues(octets);
  } else {
    for (let i = 0; i < octets.length; i++) octets[i] = Math.floor(Math.random() * 256);
  }
  octets[6] = (octets[6] & 0x0f) | 0x40;   // version 4
  octets[8] = (octets[8] & 0x3f) | 0x80;   // variante RFC 4122
  const hexa = Array.from(octets, o => o.toString(16).padStart(2, '0')).join('');
  return `${hexa.slice(0, 8)}-${hexa.slice(8, 12)}-${hexa.slice(12, 16)}-${hexa.slice(16, 20)}-${hexa.slice(20)}`;
}
