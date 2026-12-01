// 通行金鑰（FIDO2 / WebAuthn）：瀏覽器這一端。伺服器給挑戰，手機按指紋簽名，再把簽名送回去。
import { api } from "@/lib/api";
import { devPub } from "@/lib/devkey";

const dec = (s: string) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
const enc = (b: ArrayBuffer) => {
  let s = "";
  for (const x of new Uint8Array(b)) s += String.fromCharCode(x);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
};

interface Desc { id: string; type: string; transports?: string[] }
type Json = Record<string, unknown> & { challenge: string };

export const passkeySupported = () => typeof PublicKeyCredential !== "undefined" && !!navigator.credentials;

const descs = (xs: unknown) => ((xs as Desc[] | undefined) || []).map((c) => ({ ...c, id: dec(c.id) })) as PublicKeyCredentialDescriptor[];

async function create(o: Json) {
  const user = o.user as { id: string; name: string; displayName: string };
  const cred = (await navigator.credentials.create({
    publicKey: { ...o, challenge: dec(o.challenge), user: { ...user, id: dec(user.id) }, excludeCredentials: descs(o.excludeCredentials) } as unknown as PublicKeyCredentialCreationOptions,
  })) as PublicKeyCredential | null;
  if (!cred) throw new Error("沒有建立通行金鑰");
  const r = cred.response as AuthenticatorAttestationResponse;
  return { id: cred.id, rawId: enc(cred.rawId), type: cred.type, response: { clientDataJSON: enc(r.clientDataJSON), attestationObject: enc(r.attestationObject) } };
}

async function get(o: Json) {
  const cred = (await navigator.credentials.get({
    publicKey: { ...o, challenge: dec(o.challenge), allowCredentials: descs(o.allowCredentials) } as unknown as PublicKeyCredentialRequestOptions,
  })) as PublicKeyCredential | null;
  if (!cred) throw new Error("沒有收到通行金鑰");
  const r = cred.response as AuthenticatorAssertionResponse;
  return { id: cred.id, rawId: enc(cred.rawId), type: cred.type, response: { clientDataJSON: enc(r.clientDataJSON), authenticatorData: enc(r.authenticatorData), signature: enc(r.signature) } };
}

// 瀏覽器的錯誤訊息是英文，換成看得懂的話
function explain(e: unknown): Error {
  const name = (e as { name?: string })?.name;
  if (name === "NotAllowedError") return new Error("沒有成功：取消了、等太久，或這台裝置沒有登記過的通行金鑰");
  if (name === "InvalidStateError") return new Error("這支手機已經登記過了");
  if (name === "SecurityError") return new Error("這個網址不能用通行金鑰：要用家庭中控的網址開");
  if (name === "NotSupportedError") return new Error("這台裝置不支援通行金鑰");
  return e instanceof Error ? e : new Error("通行金鑰沒有成功");
}

/** 登記一把新的（會跳出手機的指紋畫面）。 */
export async function registerPasskey<T>(name?: string): Promise<T> {
  const o = await api<Json>("POST", "/api/passkeys/register/options");
  let credential;
  try {
    credential = await create(o);
  } catch (e) {
    throw explain(e);
  }
  // 剛按過指紋：順便把這個瀏覽器的裝置金鑰綁上去（或換一把新的）
  return api<T>("POST", "/api/passkeys/register", { credential, name, pub: await devPub() });
}

/** 按指紋確認身分。在外面成功後這台裝置一段時間內不用再按。 */
export async function verifyPasskey(): Promise<{ ok: boolean; key: string; left: number }> {
  const o = await api<Json>("POST", "/api/passkeys/auth/options");
  let credential;
  try {
    credential = await get(o);
  } catch (e) {
    throw explain(e);
  }
  return api("POST", "/api/passkeys/auth", { credential, pub: await devPub() });
}
