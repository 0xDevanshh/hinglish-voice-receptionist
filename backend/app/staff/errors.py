"""Problems with a login or a role. The messages are safe to show."""


class StaffError(Exception):
    status = 400
    code = "staff_error"
    message = "The request could not be completed."

    def __init__(self) -> None:
        super().__init__(self.code)


class LoginFailed(StaffError):
    """The same for every wrong detail, an unknown email, and an inactive or unassigned user."""

    status = 401
    code = "login_failed"
    message = "These login details are not correct."


class PatientLoginFailed(StaffError):
    """The same for a wrong PIN and an unknown mobile number."""

    status = 401
    code = "login_failed"
    message = "The mobile number or PIN is not correct."


class TooManyLogins(StaffError):
    status = 429
    code = "too_many_logins"
    message = "Too many attempts. Please wait and try again."

    def __init__(self, retry_after: int) -> None:
        super().__init__()
        self.retry_after = retry_after


class NotLoggedIn(StaffError):
    status = 401
    code = "not_logged_in"
    message = "Please log in."


class NotAllowed(StaffError):
    status = 403
    code = "not_allowed"
    message = "Your account can only view information."


class CrossSiteRequest(StaffError):
    status = 403
    code = "cross_site_request"
    message = "This request did not come from our website."
