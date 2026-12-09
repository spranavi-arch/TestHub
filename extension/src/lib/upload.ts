import { api } from "./api";

interface UploadTicket {
  id: string;
  upload_url: string;
  upload_headers: Record<string, string>;
}

export const MAX_FILES = 10; // per result, as in the app
export const MAX_BYTES = 25 * 1024 * 1024;

/** Same two steps as the web app: register the file, then PUT its bytes straight to storage. */
export async function attachToResult(resultId: string, file: File): Promise<void> {
  const ticket = await api<UploadTicket>("/attachments", {
    method: "POST",
    body: {
      owner_type: "result",
      owner_id: resultId,
      filename: file.name,
      size: file.size,
      mime: file.type || "application/octet-stream",
    },
  });
  const response = await fetch(ticket.upload_url, { method: "PUT", headers: ticket.upload_headers, body: file });
  if (!response.ok) throw new Error(`Uploading ${file.name} failed (${response.status})`);
}
