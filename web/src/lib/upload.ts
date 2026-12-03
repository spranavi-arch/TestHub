import { api } from "../api/client";

interface UploadTicket {
  id: string;
  upload_url: string;
  upload_headers: Record<string, string>;
}

/** Register the file with the API, then upload its bytes straight to blob storage. Returns the attachment id. */
export async function uploadAttachment(ownerType: string, ownerId: string, file: File): Promise<string> {
  const ticket = await api<UploadTicket>("/attachments", {
    method: "POST",
    body: {
      owner_type: ownerType,
      owner_id: ownerId,
      filename: file.name || "pasted-image.png",
      size: file.size,
      mime: file.type || "application/octet-stream",
    },
  });
  const response = await fetch(ticket.upload_url, { method: "PUT", headers: ticket.upload_headers, body: file });
  if (!response.ok) throw new Error(`Upload failed (${response.status})`);
  return ticket.id;
}

export const rawAttachmentUrl = (id: string) => `/api/v1/attachments/${id}/raw`;
