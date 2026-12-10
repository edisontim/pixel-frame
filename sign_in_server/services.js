// The services whose apps keep their secret on this server. Addresses and names come from each service's own docs.
//   scopes                the permissions asked, written the way the service wants them
//   authorize_parameters  extra sign-in parameters
//   token_parameters      extra token-request parameters
//   client_authentication "basic": the app's ID and secret go in a header instead of the form
//   answer_field          where the tokens sit when the service wraps its answer
export const SERVICES = {
  strava: {
    authorize_url: "https://www.strava.com/oauth/authorize",
    token_url: "https://www.strava.com/oauth/token",
    scopes: "activity:read",
  },
  "google-calendar": {
    authorize_url: "https://accounts.google.com/o/oauth2/v2/auth",
    token_url: "https://oauth2.googleapis.com/token",
    scopes: "https://www.googleapis.com/auth/calendar.events.readonly",
    // Without these Google gives a refresh token only the first time.
    authorize_parameters: { access_type: "offline", prompt: "consent" },
  },
  oura: {
    authorize_url: "https://cloud.ouraring.com/oauth/authorize",
    token_url: "https://api.ouraring.com/oauth/token",
    scopes: "daily",
  },
  withings: {
    authorize_url: "https://account.withings.com/oauth2_user/authorize2",
    token_url: "https://wbsapi.withings.net/v2/oauth2",
    scopes: "user.activity",
    token_parameters: { action: "requesttoken" },
    answer_field: "body",
  },
};

// Services that take an app described by a public document instead of a registered one (no secret, no app to
// create): the document is served at /clients/<name>.json and that address is the app's ID.
export const CLIENT_DOCUMENTS = {
  todoist: { client_name: "Patrick", grant_types: ["authorization_code", "refresh_token"], response_types: ["code"], token_endpoint_auth_method: "none" },
};
