import { preselectionnerColonnes } from './preselection-colonnes';

describe('preselectionnerColonnes', () => {
  it('« Nom » ne prend pas la colonne « Prénom », quel que soit l\'ordre du fichier', () => {
    const champs = ['prenom', 'nom', 'email'] as const;
    expect(preselectionnerColonnes(champs, ['Prénom', 'Nom', 'Email'])).toEqual({ prenom: 'Prénom', nom: 'Nom', email: 'Email' });
    expect(preselectionnerColonnes(['nom', 'email'] as const, ['Prénom', 'Nom', 'E-mail'])).toEqual({ nom: 'Nom', email: 'E-mail' });
    // Sans colonne « Nom », rien n'est proposé plutôt que le prénom.
    expect(preselectionnerColonnes(['nom'] as const, ['Prénom', 'Courriel'])).toEqual({});
  });

  it('« Adresse » ne prend pas « Adresse email » quand une colonne « Adresse » existe', () => {
    expect(preselectionnerColonnes(['email', 'adresse'] as const, ['Adresse email', 'Adresse']))
      .toEqual({ adresse: 'Adresse', email: 'Adresse email' });
  });

  it('reconnaît un en-tête plus long ou écrit autrement, sans donner deux fois la même colonne', () => {
    expect(preselectionnerColonnes(['nom', 'telephone', 'mode_alerte'] as const,
      ['Nom du contact', 'Téléphone portable', 'Mode alerte']))
      .toEqual({ nom: 'Nom du contact', telephone: 'Téléphone portable', mode_alerte: 'Mode alerte' });
    expect(preselectionnerColonnes(['nom', 'organisme'] as const, ['Nom organisme'])).toEqual({ nom: 'Nom organisme' });
  });
});
