import type { UserManager } from "oidc-client-ts";

const authority = process.env.NEXT_PUBLIC_OIDC_ISSUER;
const client_id = process.env.NEXT_PUBLIC_OIDC_CLIENT_ID;
export const accountMode = Boolean(authority || client_id);
let manager: Promise<UserManager> | undefined;
export function identity() {
  if (!authority || !client_id || !authority.startsWith("https://"))
    throw Error("Check account settings.");
  return (manager ??= import("oidc-client-ts").then(
    ({ UserManager }) =>
      new UserManager({
        authority,
        client_id,
        redirect_uri: location.origin + "/",
        response_type: "code",
        scope: process.env.NEXT_PUBLIC_OIDC_SCOPE || "openid profile",
        automaticSilentRenew: false,
        loadUserInfo: false,
        monitorSession: false,
      }),
  ));
}
export async function bearer() {
  const user = await (await identity()).getUser();
  if (!user || user.expired)
    throw Error("Sign in again to access your library.");
  return "Bearer " + user.access_token;
}
