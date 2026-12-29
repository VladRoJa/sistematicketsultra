import { HttpBackend, HttpClient } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { Observable } from 'rxjs';

import { environment } from '../../environments/environment';
import { fileClientId, uploadFile } from './support-chat-files';

export interface PhoneTopic {
  subject: string;
  branch_name: string;
}

/** Usa el código del QR. Va aparte de la sesión: una vencida en el celular no estorba. */
@Injectable({ providedIn: 'root' })
export class SupportPhoneUploadService {
  private readonly apiUrl = `${environment.apiUrl}/support-chat/phone`;
  private readonly http: HttpClient;

  constructor(backend: HttpBackend) {
    this.http = new HttpClient(backend);
  }

  getTopic(token: string): Observable<PhoneTopic> {
    return this.http.post<PhoneTopic>(`${this.apiUrl}/topic`, { token });
  }

  sendFile(token: string, file: File, onProgress: (percent: number) => void): Observable<null> {
    const fields = { token, client_id: fileClientId(file) };
    return uploadFile<null>(this.http, `${this.apiUrl}/files`, file, fields, onProgress);
  }
}
