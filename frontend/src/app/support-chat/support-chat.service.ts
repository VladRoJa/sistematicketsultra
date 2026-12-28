import { Injectable } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Observable } from 'rxjs';
import { map } from 'rxjs/operators';

import { environment } from '../../environments/environment';

export type SupportSide = 'BRANCH' | 'SUPPORT';
export type SupportState = 'NEW' | 'IN_PROGRESS' | 'PENDING_CLOSE' | 'CLOSED';

export type SupportFilter = 'open' | 'closed' | 'unclassified';
export type SupportClassificationStatus = 'PENDING' | 'SUGGESTED' | 'CONFIRMED' | 'NOT_SUPPORT';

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
  ticket_id: number;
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
  close_result: 'CONFIRMED' | 'AUTO' | null;
  unconfirmed_side: SupportSide | null;
}

export interface SupportMessage {
  id: number;
  kind: 'USER' | 'SYSTEM';
  side: SupportSide | null;
  author: string | null;
  body: string;
  created_at: string;
}

export interface SupportMessagePage {
  conversation: SupportConversation;
  messages: SupportMessage[];
  has_more: boolean;
}

export interface SupportClassification {
  id: number;
  label: string;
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

export type SupportCategory = { classification_id: number } | { not_support: true };

export type SupportResolution = SupportCategory & { resolution_note: string };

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

  take(conversationId: number): Observable<SupportConversation> {
    return this.post(`${this.conversationUrl(conversationId)}/take`, {});
  }

  registerVideoCall(conversationId: number): Observable<SupportConversation> {
    return this.post(`${this.conversationUrl(conversationId)}/video-call`, {});
  }

  classify(
    conversationId: number, body: SupportCategory | SupportResolution,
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
