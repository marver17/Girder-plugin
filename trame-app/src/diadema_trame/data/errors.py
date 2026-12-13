"""Errori del dominio: la UI cattura GirderError e sceglie per sottoclasse."""


class GirderError(Exception):
    """Radice degli errori del layer dati."""


class SessioneScaduta(GirderError):
    """Token scaduto o revocato (401, oppure utente anonimo): la UI torna al login."""


class PermessoNegato(GirderError):
    """403, o credenziali errate al login."""


class RicercaTroppoAmpia(GirderError):
    """La ricerca BIDS supera il tetto di nodi visitati."""


class NonTrovato(GirderError):
    """400/404: Girder risponde cosi' anche per ID inesistenti."""


class ReteNonRaggiungibile(GirderError):
    """Girder non raggiungibile."""


class LivelloProprioRidotto(GirderError):
    """L'utente tenta di abbassare il proprio livello sotto admin: rifiutato per non perdere l'accesso."""
