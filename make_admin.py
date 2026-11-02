import getpass
import secrets
from werkzeug.security import generate_password_hash

# sets up the admin login:
#   python make_admin.py
# then paste the lines it prints into your .env file.
# only the hash is stored, never the password itself, so even someone who reads .env
# can't see what the password is

MIN_LENGTH = 10


def main():
    username = input("Admin username: ").strip()
    if not username:
        print("Username can't be empty.")
        return

    # getpass hides the password while you type it
    password = getpass.getpass("Admin password: ")
    if len(password) < MIN_LENGTH:
        print(f"Password must be at least {MIN_LENGTH} characters.")
        return
    if getpass.getpass("Type it again: ") != password:
        print("Passwords didn't match.")
        return

    print("\nAdd these lines to your .env file (and don't commit .env):\n")
    print(f"ADMIN_USERNAME={username}")
    # single quotes so python-dotenv doesn't treat the $ signs in the hash as variables
    print(f"ADMIN_PASSWORD_HASH='{generate_password_hash(password)}'")
    print(f"SECRET_KEY={secrets.token_hex(32)}")


if __name__ == "__main__":
    main()
