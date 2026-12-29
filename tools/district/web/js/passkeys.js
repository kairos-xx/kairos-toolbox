"use strict";
/** @typedef {{type:PublicKeyCredentialType,id:string,transports?:AuthenticatorTransport[]}} CredentialDescriptorJson */
/** @typedef {Omit<PublicKeyCredentialUserEntity,"id"> & {id:string}} CredentialUserJson */
/** @typedef {Omit<PublicKeyCredentialCreationOptions,"challenge"|"user"|"excludeCredentials"> & {challenge:string,user:CredentialUserJson,excludeCredentials?:CredentialDescriptorJson[]}} CreationOptionsJson */
/** @typedef {Omit<PublicKeyCredentialRequestOptions,"challenge"|"allowCredentials"> & {challenge:string,allowCredentials?:CredentialDescriptorJson[]}} RequestOptionsJson */
/** @typedef {{request_id:string,options:CreationOptionsJson}} PasskeyRegistration */
/** @typedef {{authenticated?:boolean,url?:string}} AuthenticationResult */
/**
 * Decode base64url text into bytes.
 *
 * @param {string} value Base64url-encoded text.
 * @returns {ArrayBuffer} Decoded bytes.
 */
const decodeBase64Url = value => {
  const padded = value.replaceAll("-", "+").replaceAll("_", "/").padEnd(Math.ceil(value.length / 4) * 4, "=");
  const bytes = Uint8Array.from(atob(padded), character => character.charCodeAt(0));
  const buffer = new ArrayBuffer(bytes.byteLength);
  new Uint8Array(buffer).set(bytes);
  return buffer;
};
/**
 * Encode binary data as unpadded base64url text.
 *
 * @param {ArrayBuffer|ArrayBufferView} value Binary data to encode.
 * @returns {string} Base64url-encoded text.
 */
const encodeBase64Url = value => {
  const bytes = value instanceof ArrayBuffer ? new Uint8Array(value) : new Uint8Array(value.buffer, value.byteOffset, value.byteLength);
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
};
/**
 * Convert a JSON credential descriptor to the WebAuthn binary form.
 *
 * @param {CredentialDescriptorJson} item JSON credential descriptor.
 * @returns {PublicKeyCredentialDescriptor} WebAuthn credential descriptor.
 */
const credentialDescriptor = item => ({...item, id: decodeBase64Url(item.id)});
/**
 * Convert server registration options to WebAuthn creation options.
 *
 * @param {CreationOptionsJson} options JSON options from the server.
 * @returns {PublicKeyCredentialCreationOptions} WebAuthn creation options.
 */
const creationOptions = options => {
  const {challenge, user, excludeCredentials, ...rest} = options;
  return {
    ...rest,
    challenge: decodeBase64Url(challenge),
    user: {...user, id: decodeBase64Url(user.id)},
    ...(excludeCredentials === undefined ? {} : {excludeCredentials: excludeCredentials.map(credentialDescriptor)}),
  };
};
/**
 * Convert server authentication options to WebAuthn request options.
 *
 * @param {RequestOptionsJson} options JSON options from the server.
 * @returns {PublicKeyCredentialRequestOptions} WebAuthn request options.
 */
const requestOptions = options => {
  const {challenge, allowCredentials, ...rest} = options;
  return {
    ...rest,
    challenge: decodeBase64Url(challenge),
    ...(allowCredentials === undefined ? {} : {allowCredentials: allowCredentials.map(credentialDescriptor)}),
  };
};
/**
 * Serialize a WebAuthn registration credential for the server.
 *
 * @param {PublicKeyCredential} credential Registration credential.
 * @returns {Record<string, unknown>} JSON-compatible credential payload.
 * @throws {TypeError} If the credential does not contain an attestation response.
 */
const registrationCredential = credential => {
  if (!("attestationObject" in credential.response)) throw new TypeError("Expected a WebAuthn attestation response.");
  const response = /** @type {AuthenticatorAttestationResponse} */ (credential.response);
  return {
    id: credential.id,
    rawId: encodeBase64Url(credential.rawId),
    type: credential.type,
    authenticatorAttachment: credential.authenticatorAttachment,
    clientExtensionResults: credential.getClientExtensionResults(),
    response: {
      attestationObject: encodeBase64Url(response.attestationObject),
      clientDataJSON: encodeBase64Url(response.clientDataJSON),
      transports: typeof response.getTransports === "function" ? response.getTransports() : [],
    },
  };
};
/**
 * Serialize a WebAuthn authentication credential for the server.
 *
 * @param {PublicKeyCredential} credential Authentication credential.
 * @returns {Record<string, unknown>} JSON-compatible credential payload.
 * @throws {TypeError} If the credential does not contain an assertion response.
 */
const authenticationCredential = credential => {
  if (!("authenticatorData" in credential.response) || !("signature" in credential.response)) throw new TypeError("Expected a WebAuthn assertion response.");
  const response = /** @type {AuthenticatorAssertionResponse} */ (credential.response);
  return {
    id: credential.id,
    rawId: encodeBase64Url(credential.rawId),
    type: credential.type,
    authenticatorAttachment: credential.authenticatorAttachment,
    clientExtensionResults: credential.getClientExtensionResults(),
    response: {
      authenticatorData: encodeBase64Url(response.authenticatorData),
      clientDataJSON: encodeBase64Url(response.clientDataJSON),
      signature: encodeBase64Url(response.signature),
      userHandle: response.userHandle === null ? null : encodeBase64Url(response.userHandle),
    },
  };
};
/**
 * Complete a passkey registration ceremony with the server.
 *
 * @param {PasskeyRegistration} registration Server ceremony.
 * @returns {Promise<boolean>} Whether the server accepted the registration.
 */
export const registerPasskey = async registration => {
  if (!window.PublicKeyCredential || !registration) return false;
  const credential = await navigator.credentials.create({publicKey: creationOptions(registration.options)});
  if (!(credential instanceof window.PublicKeyCredential)) return false;
  const response = await fetch("/passkey/register", {
    method: "POST",
    cache: "no-store",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({request_id: registration.request_id, credential: registrationCredential(credential)}),
  });
  return response.ok;
};
/**
 * Complete a passkey authentication ceremony with the server.
 *
 * @param {string} requestId Pending ceremony identity.
 * @param {RequestOptionsJson} options Server options.
 * @returns {Promise<AuthenticationResult|null>} Server result, or null when
 *     authentication is unavailable or rejected.
 */
export const authenticatePasskey = async (requestId, options) => {
  if (!window.PublicKeyCredential) return null;
  const credential = await navigator.credentials.get({publicKey: requestOptions(options)});
  if (!(credential instanceof window.PublicKeyCredential)) return null;
  const response = await fetch("/passkey/authenticate", {
    method: "POST",
    cache: "no-store",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({request_id: requestId, credential: authenticationCredential(credential)}),
  });
  return response.ok ? response.json() : null;
};
