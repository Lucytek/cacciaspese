"""Gestione account da terminale.
Uso: python -m app.utenti elenco | aggiungi NOME | password NOME | elimina NOME"""
import getpass
import sys

from . import auth


def chiedi_password():
    while True:
        p1 = getpass.getpass("Password (minimo 10 caratteri): ")
        if len(p1) < 10:
            print("Troppo corta.")
            continue
        if getpass.getpass("Ripeti la password: ") != p1:
            print("Le due password non coincidono.")
            continue
        return p1


def main(argv):
    if not argv or argv[0] == "elenco":
        for u in auth.list_users():
            print(u["username"])
        return 0
    cmd, name = argv[0], (argv[1] if len(argv) > 1 else "")
    try:
        if cmd == "aggiungi":
            auth.add_user(name, chiedi_password())
            print(f"Utente {name.lower()} creato.")
        elif cmd == "password":
            if not auth.find_user(name):
                raise ValueError("Utente inesistente")
            auth.set_password(name, chiedi_password())
            print("Password cambiata: quell'utente dovrà rifare l'accesso.")
        elif cmd == "elimina":
            if input(f"Eliminare {name} e TUTTE le sue spese? Scrivi si per confermare: ").strip().lower() != "si":
                print("Annullato.")
                return 1
            auth.delete_user(name)
            print("Eliminato.")
        else:
            print(__doc__)
            return 1
    except ValueError as e:
        print("Errore:", e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
