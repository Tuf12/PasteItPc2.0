// Every studio call goes through here. Failures keep the HTTP status
// and the JSON body so the UI can show the server's detail string.

export async function send(method, path, body) {
  const response = await fetch(path, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(data.detail || "Request failed");
    error.status = response.status;
    error.payload = data;
    throw error;
  }
  return data;
}

export function getJSON(path) {
  return send("GET", path);
}

// Reference clips and recordings are posted as raw bytes, not JSON.
export async function sendFile(path, file) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": file.type || "application/octet-stream" },
    body: file,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(data.detail || "Request failed");
    error.status = response.status;
    throw error;
  }
  return data;
}
