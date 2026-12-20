# Set up my only Academy owner

This checklist applies to the reviewed workspace build. The older confirmed Oracle revision predates this owner gate. Current live version, account, runtime settings and launcher are unverified. No provisioning was performed. First try this with a disposable staging project and accounts. Do not point staging at live databases.

| Normal customer | Single Academy owner |
| --- | --- |
| Use Sign in and the signup form. Confirm the email. | Use the same verified email and password login. Choose one account below. |
| Receives normal plan access. Academic verification has no administrative effect. | The API checks one server-configured Supabase UID on every request. There is no second password or public owner signup. |

## Choose one path

1. **Reuse an account.** In your own Supabase dashboard open the correct project → Authentication → Users. Find your account, open its details, confirm that its email is verified and that you can sign in with email and password. Copy only its **User UID**. A billing ID, address or provider ID will not work.
2. **Use a dedicated account.** In that same project choose Authentication → Users → Add user → Send invitation. Enter the private owner email and select Invite user. Open the invitation yourself, confirm the email and choose a password only in the legitimate setup form. If the invitation only confirms the email, sign out and use the site's password recovery below. Confirm the user in Users and copy only its **User UID**. Sign out of any invitation session. [Supabase Users guide](https://supabase.com/docs/guides/auth/users)

## Check or set the one runtime setting privately

Compare the UID privately with ACADEMY_OWNER_SUB in the existing app service configuration. If already equal, no change is needed. An unexpected different UID may already designate an owner. Resolve that before replacing it. Never post the value or a configuration dump.

To check the running mapping on Ubuntu without printing the UID, use Bash locally on the server as the authorized operator only. Replace APP_CONTAINER with the known name. This command assumes the Python runtime from this repository.

```bash
read -rs -p 'User UID from Supabase: ' owner_uid
printf '%s' "$owner_uid" | docker exec -i APP_CONTAINER python -c 'import os,sys,uuid
s=os.getenv("ACADEMY_OWNER_SUB","").strip()
try: uuid.UUID(s)
except ValueError: print("unset or malformed")
else: print("matches" if s==sys.stdin.read().strip() else "different")'
unset owner_uid
```

If unset, place **ACADEMY_OWNER_SUB=<verified-user-uid>** in the existing private server-side runtime environment. Replace the placeholder. Do not put it in a frontend variable, repository, build argument or image. The actual Oracle service name, launch method and runtime file location have not been provided. Identify the existing launcher before proceeding.

- **Compose** — use the service's actual env_file or environment mapping. A project .env alone may only supply interpolation. From the same project with the same file flags run `docker compose up -d --no-deps --no-build --pull never --force-recreate SERVICE` with the existing verified image. Confirm that its local tag still points to the intended image.
- **Docker run** — update the existing protected --env-file or the original launcher environment passed with -e ACADEMY_OWNER_SUB. Keep the running image ID, all existing flags, network, port, mounts and settings. Follow the stop and rename procedure in REVIEW_RELEASE.md. A restart alone cannot change the container environment. Never delete volumes.
- If supervised another way, first confirm the launcher type and service name. No credentials or configuration contents are needed. Apply runtime-only changes separately from any code upgrade.

## How to access my Academy Dashboard

1. Sign out and sign in on the normal homepage with the verified email and password. Open **/admin/academics/** on the same origin. This route is verified in the review build. There is no separate Academy sign-in. The page's Return to search link leads to the ordinary sign-in form.
2. Expect All Users, Academic and Jobs. Jobs reports current process activity and restored history. It cannot monitor other workers. In a different private browser session, sign in as an ordinary user. Opening the same path must give no records. Also test signed out.
3. A page shell can load without authorization. The data check is GET /api/admin/access. Missing or invalid owner configuration gives 404 on this build. A missing or unverifiable session gives 401. A different UID, unconfirmed email, recovery, invite or non-password session gives 403. An expired session can fail verification or the expiry check. Sign in again. If ACADEMY_REQUIRE_MFA=1 the password session also needs AAL2. There is no factor enrollment or challenge UI here. Confirm a supported flow in staging before requiring it.

## Forgot my password

On the normal site choose Sign in → Forgot password? Enter your email and request a link. A neutral response protects registration status. Open the latest email in the same browser and profile that requested it. The configured Supabase redirect allowlist must accept the exact site origin and /reset-password/ path. If the link expired or was already used, request a fresh link. Set the password privately, then sign in normally. This never changes the configured UID or grants owner access.
