import { Injectable } from '@angular/core';
import { HttpClient, HttpEventType, HttpParams, HttpResponse } from '@angular/common/http';
import { Observable } from 'rxjs';
import { filter, map, tap } from 'rxjs/operators';

import { environment } from '../../environments/environment';

export type SupportSide = 'BRANCH' | 'SUPPORT';
export type SupportState = 'NEW' | 'IN_PROGRESS' | 'PENDING_CLOSE' | 'CLOSED';

export type SupportFilter = 'open' | 'closed' | 'unclassified';
export type SupportClassificationStatus = 'PENDING' | 'SUGGESTED' | 'CONFIRMED' | 'NOT_SUPPORT';
export type SupportNotSupportReason = 'QUERY' | 'OTHER_AREA';

export interface SupportChatAccess {
  allowed: boolean;
  side?: SupportSide;
  branch_name?: string | null;
  username?: string;
  name_required?: boolean;
  /** null: la suite no tiene avisos fuera de la página. */
  push_public_key?: string | null;
}

export interface SupportConversation {
  id: number;
  /** null: sigue abierta sin ticket, o no fue un soporte. */
  ticket_id: number | null;
  branch_id: number;
  branch_name: string;
  subject: string;
  state: SupportState;
  assigned_to: string | null;
  created_at: string;
  last_activity_at: string;
  close_requested_side: SupportSide | null;
  close_deadline_at: string | null;
  resolution_note: string | null;
  classification_id: number | null;
  classification_status: SupportClassificationStatus;
  suggested_classification_id: number | null;
  needs_classification: boolean;
  close_result: 'CONFIRMED' | 'AUTO' | 'DIRECT' | null;
  unconfirmed_side: SupportSide | null;
}

export interface SupportAttachment {
  kind: 'IMAGE' | 'VIDEO';
  size_bytes: number;
  deleted: boolean;
}

export interface SupportMessage {
  id: number;
  kind: 'USER' | 'SYSTEM';
  side: SupportSide | null;
  author: string | null;
  body: string;
  created_at: string;
  attachment: SupportAttachment | null;
}

export interface SupportMessagePage {
  conversation: SupportConversation;
  messages: SupportMessage[];
  has_more: boolean;
}

export interface SupportClassification {
  id: number;
  /** Ruta completa en una línea. */
  label: string;
  path: string[];
}

export interface SupportUnread {
  conversation_id: number;
  subject: string;
  branch_name: string;
  count: number;
  last_message_id: number;
}

export interface SupportPushDevice {
  endpoint: string;
  p256dh: string;
  auth: string;
  confirm: boolean;
}

export interface SupportDraft {
  text: string;
  client_id: string;
  author_name: string;
}

export interface SupportTicketLink {
  ticket_id: number;
  conversation_id: number;
}

export type SupportResolution =
  | { classification_id: number; resolution_note: string }
  | { not_support: true; reason: SupportNotSupportReason; resolution_note: string };

@Injectable({ providedIn: 'root' })
export class SupportChatService {
  private readonly apiUrl = `${environment.apiUrl}/support-chat`;

  constructor(private readonly http: HttpClient) {}

  getAccess(): Observable<SupportChatAccess> {
    return this.http.get<SupportChatAccess>(`${this.apiUrl}/access`);
  }

  getClassifications(): Observable<SupportClassification[]> {
    return this.http
      .get<{ classifications: SupportClassification[] }>(`${this.apiUrl}/classifications`)
      .pipe(map(response => response.classifications));
  }

  getConversations(status: SupportFilter): Observable<SupportConversation[]> {
    const params = new HttpParams().set('status', status);
    return this.http
      .get<{ conversations: SupportConversation[] }>(`${this.apiUrl}/conversations`, { params })
      .pipe(map(response => response.conversations));
  }

  registerDevice(device: SupportPushDevice): Observable<boolean> {
    return this.http
      .post<{ delivered: boolean }>(`${this.apiUrl}/devices`, device)
      .pipe(map(response => response.delivered));
  }

  removeDevice(endpoint: string): Observable<void> {
    return this.http.post<void>(`${this.apiUrl}/devices/remove`, { endpoint });
  }

  /** Lo más reciente primero. */
  getUnread(): Observable<SupportUnread[]> {
    return this.http
      .get<{ conversations: SupportUnread[] }>(`${this.apiUrl}/unread`)
      .pipe(map(response => response.conversations));
  }

  markRead(conversationId: number, messageId: number): Observable<void> {
    return this.http.post<void>(
      `${this.conversationUrl(conversationId)}/read`, { message_id: messageId },
    );
  }

  getMessages(conversationId: number, afterId: number): Observable<SupportMessagePage> {
    const params = new HttpParams().set('after_id', afterId);
    return this.http.get<SupportMessagePage>(
      `${this.conversationUrl(conversationId)}/messages`, { params },
    );
  }

  createConversation(draft: SupportDraft): Observable<SupportConversation> {
    return this.post(`${this.apiUrl}/conversations`, draft);
  }

  sendMessage(conversationId: number, draft: SupportDraft): Observable<SupportConversation> {
    return this.post(`${this.conversationUrl(conversationId)}/messages`, draft);
  }

  sendFile(
    conversationId: number, file: File, draft: SupportDraft, onProgress: (percent: number) => void,
  ): Observable<SupportConversation> {
    const form = new FormData();
    form.set('file', file);
    form.set('text', draft.text);
    form.set('client_id', draft.client_id);
    form.set('author_name', draft.author_name);
    return this.http
      .post<{ conversation: SupportConversation }>(
        `${this.conversationUrl(conversationId)}/files`, form,
        { observe: 'events', reportProgress: true },
      )
      .pipe(
        tap(event => {
          if (event.type === HttpEventType.UploadProgress && event.total) {
            onProgress(Math.round(100 * event.loaded / event.total));
          }
        }),
        filter((event): event is HttpResponse<{ conversation: SupportConversation }> =>
          event.type === HttpEventType.Response),
        map(response => response.body!.conversation),
      );
  }

  getFile(messageId: number): Observable<Blob> {
    return this.http.get(`${this.apiUrl}/files/${messageId}`, { responseType: 'blob' });
  }

  take(conversationId: number): Observable<SupportConversation> {
    return this.post(`${this.conversationUrl(conversationId)}/take`, {});
  }

  createTicket(conversationId: number): Observable<SupportConversation> {
    return this.post(`${this.conversationUrl(conversationId)}/ticket`, {});
  }

  /** Tickets que se atienden desde un asunto abierto; vacío si el usuario no tiene chat. */
  getTicketLinks(): Observable<SupportTicketLink[]> {
    return this.http
      .get<{ links: SupportTicketLink[] }>(`${this.apiUrl}/ticket-links`)
      .pipe(map(response => response.links));
  }

  registerVideoCall(conversationId: number): Observable<SupportConversation> {
    return this.post(`${this.conversationUrl(conversationId)}/video-call`, {});
  }

  classify(
    conversationId: number, body: { classification_id: number } | SupportResolution,
  ): Observable<SupportConversation> {
    return this.post(`${this.conversationUrl(conversationId)}/classify`, body);
  }

  requestClose(
    conversationId: number, body: SupportResolution | { author_name: string },
  ): Observable<SupportConversation> {
    return this.post(`${this.conversationUrl(conversationId)}/close`, body);
  }

  confirmClose(
    conversationId: number, body: SupportResolution | { author_name: string },
  ): Observable<SupportConversation> {
    return this.post(`${this.conversationUrl(conversationId)}/close/confirm`, body);
  }

  rejectClose(conversationId: number, authorName: string): Observable<SupportConversation> {
    return this.post(
      `${this.conversationUrl(conversationId)}/close/reject`, { author_name: authorName },
    );
  }

  private conversationUrl(conversationId: number): string {
    return `${this.apiUrl}/conversations/${conversationId}`;
  }

  private post(url: string, body: object): Observable<SupportConversation> {
    return this.http
      .post<{ conversation: SupportConversation }>(url, body)
      .pipe(map(response => response.conversation));
  }
}
