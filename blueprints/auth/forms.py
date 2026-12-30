
from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    HiddenField,
    PasswordField,
    SelectField,
    StringField,
    SubmitField,
)
from wtforms.validators import (
    DataRequired,
    Length,
    ValidationError,
)


class LoginForm(FlaskForm):
    """Form untuk autentikasi pengguna."""

    username = StringField(
        "Nama guru",
        validators=[
            DataRequired(),
            Length(max=120),
        ],
    )

    password = PasswordField(
        "NIP / NUPTK / NUPT",
        validators=[
            DataRequired(),
            Length(max=256),
        ],
    )

    role = SelectField(
        "Masuk sebagai",
        choices=[
            ("GURU", "Guru"),
            ("WALI_KELAS", "Wali Kelas"),
            ("ADMIN", "Administrasi"),
        ],
        validators=[
            DataRequired(),
        ],
        validate_choice=True,
    )

    remember = BooleanField("Ingat saya")

    submit = SubmitField("Masuk ke dashboard")


class ChangePasswordForm(FlaskForm):
    """Form untuk mengganti kata sandi pengguna."""

    current_password = PasswordField(
        "Kata sandi saat ini",
        validators=[
            DataRequired(),
        ],
    )

    new_password = PasswordField(
        "Kata sandi baru",
        validators=[
            DataRequired(),
            Length(min=12, max=256),
        ],
    )

    confirm_password = PasswordField(
        "Ulangi kata sandi baru",
        validators=[
            DataRequired(),
        ],
    )

    submit = SubmitField("Simpan kata sandi baru")

    def validate_confirm_password(self, field):
        """Memastikan konfirmasi kata sandi sesuai."""

        if field.data != self.new_password.data:
            raise ValidationError(
                "Konfirmasi kata sandi tidak sama."
            )


class AdminResetPasswordForm(FlaskForm):
    """Form bagi administrator untuk menetapkan kata sandi baru."""

    target_user_id = HiddenField(
        validators=[
            DataRequired(),
        ],
    )

    current_password = PasswordField(
        "Kata sandi admin",
        validators=[
            DataRequired(),
        ],
    )

    identity_verification = PasswordField(
        "NIP / NUPTK atau kata sandi awal guru",
        validators=[DataRequired(), Length(max=256)],
    )

    new_password = PasswordField(
        "Kata sandi baru",
        validators=[
            DataRequired(),
            Length(min=12, max=256),
        ],
    )

    confirm_password = PasswordField(
        "Ulangi kata sandi baru",
        validators=[
            DataRequired(),
        ],
    )

    submit = SubmitField("Simpan kata sandi baru")

    def validate_confirm_password(self, field):
        if field.data != self.new_password.data:
            raise ValidationError("Konfirmasi kata sandi tidak sama.")


