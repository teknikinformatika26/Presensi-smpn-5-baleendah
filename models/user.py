
from flask_login import UserMixin


class User(UserMixin):
    """
    Model pengguna untuk Flask-Login.
    Menggunakan dokumen dari koleksi MongoDB 'users'.
    """

    def __init__(self, document):
        if not document:
            raise ValueError("Dokumen pengguna tidak boleh kosong.")

        # Identitas akun
        self.id = str(document["_id"])
        self.session_version = str(document.get("session_version", "0"))
        self.teacher_id = document.get("teacher_id")
        self.username = document.get("username", "")

        # Hak akses
        self.roles = document.get("roles", [])

        # Mendukung kedua nama field status akun.
        # Struktur database saat ini menggunakan 'active'.
        # Struktur lama mungkin menggunakan 'is_active'.
        if "active" in document:
            active_value = document["active"]
        else:
            active_value = document.get("is_active", False)

        self._active = active_value is True

        # Status perubahan password
        self.must_change_password = document.get("must_change_password") is True

        # Peran yang sedang digunakan
        self.active_role = None

    @property
    def is_active(self):
        """
        Dibaca oleh Flask-Login untuk memastikan akun aktif.
        """
        return self._active

    @property
    def is_authenticated(self):
        """
        Menandakan pengguna sudah terautentikasi.
        """
        return True

    @property
    def is_anonymous(self):
        """
        Pengguna ini bukan pengguna anonim.
        """
        return False

    def get_id(self):
        """
        Mengikat sesi Flask-Login ke versi kredensial akun.
        """
        return f"{self.id}:{self.session_version}"

    @classmethod
    def from_document(cls, document):
        """
        Membuat objek User dari dokumen MongoDB.
        """
        if not document:
            return None

        return cls(document)
