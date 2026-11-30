from flask_wtf import FlaskForm
from wtforms import BooleanField, SelectMultipleField, StringField
from wtforms.validators import DataRequired, Length

from arxiver.models import *


class MagicLinkForm(FlaskForm):
    """Carries the CSRF token for the sign-in form.

    Email validity is checked in the view (magiclink.valid_email) because the
    view has to answer identically whether or not the address can sign in --
    so form-level validation errors would themselves leak which addresses the
    allowlist accepts.
    """
    email = StringField('email')


class AuthorForm(FlaskForm):
    """Which of the reader's feeds should follow which of these authors.

    The choices are the authorisation check: validation rejects any feed the
    reader doesn't own, so nothing may act on this form unless it validates.
    """
    feeds = SelectMultipleField(coerce=int)
    authors = SelectMultipleField(coerce=int)

    def __init__(self, user, candidates, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.feeds.choices = [(f.id, f.name) for f in user.feeds]
        self.authors.choices = [(a.id, str(a)) for a in candidates]


# learned from https://gist.github.com/kageurufu/6813878
class FeedForm(FlaskForm):
    name = StringField('Name', validators=[DataRequired(), Length(max=120)])
    public = BooleanField('Public')

    def populate_obj(self, obj):
        obj.public = self.public.data
        obj.name = self.name.data
        obj.timestamp = datetime.datetime.utcnow()

        return obj

    def validate_csrf_only(self):
        """For actions that need the token but none of the fields."""
        return self.csrf_token.validate(self)


class EditForm(FlaskForm):
    nickname = StringField('nickname', validators=[DataRequired()])
    fullname = StringField('fullname')
    email = StringField('email')


    def __init__(self, original_nickname, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.original_nickname = original_nickname

    def validate(self, extra_validators=None):
        if not super().validate(extra_validators=extra_validators):
            return False
        if self.nickname.data == self.original_nickname:
            return True
        user = User.query.filter_by(nickname=self.nickname.data).first()
        if user != None:
            self.nickname.errors.append('This nickname is already in use. Please choose another one.')
            return False

        return True
