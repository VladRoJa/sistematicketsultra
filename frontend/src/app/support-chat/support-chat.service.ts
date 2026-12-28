import { Injectable } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Observable } from 'rxjs';
import { map } from 'rxjs/operators';

import { environment } from '../../environments/environment';

export type SupportSide = 'BRANCH' | 'SUPPORT';
export type SupportState = 'NEW' | 'IN_PROGRESS' | 'PENDING_CLOSE' | 'CLOSED';

export interface SupportChatAccess {
  allowed: boolean;
  side?: SupportSide;
  branch_name?: string | null;
  username?: string;
  name_required?: boolean;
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

export interface SupportDraft {
  text: string;
  client_id: string;
  author_name: string;
}

export interface SupportResolution {
  classification_id: number;
  resolution_note: string;
}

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

  getConversations(closed: boolean): Observable<SupportConversation[]> {
    const params = new HttpParams().set('status', closed ? 'closed' : 'open');
    return this.http
      .get<{ conversations: SupportConversation[] }>(`${this.apiUrl}/conversations`, { params })
      .pipe(map(response => response.conversations));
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
