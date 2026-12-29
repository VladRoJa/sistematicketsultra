import { CommonModule } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { Component, OnInit } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { concat, defer } from 'rxjs';
import { finalize, tap } from 'rxjs/operators';

import { addFiles } from './support-chat-files';
import { SupportFilePickerComponent } from './support-file-picker.component';
import { PhoneTopic, SupportPhoneUploadService } from './support-phone-upload.service';

const GENERIC_ERROR = 'No se pudo mandar. Revisa tu conexión e inténtalo de nuevo.';

/** Lo que abre el QR del chat en un celular, sin iniciar sesión. */
@Component({
  selector: 'app-support-phone-upload',
  standalone: true,
  imports: [CommonModule, SupportFilePickerComponent],
  templateUrl: './support-phone-upload.component.html',
  styleUrls: ['./support-phone-upload.component.css'],
})
export class SupportPhoneUploadComponent implements OnInit {
  topic: PhoneTopic | null = null;
  files: File[] = [];
  percent: number | null = null;
  sent = false;
  error = '';
  /** El código venció o el asunto se cerró: ya no hay nada que hacer aquí. */
  finished = false;

  private readonly token = this.route.snapshot.paramMap.get('codigo') ?? '';

  constructor(
    private readonly route: ActivatedRoute,
    private readonly phone: SupportPhoneUploadService,
  ) {}

  ngOnInit(): void {
    this.phone.getTopic(this.token).subscribe({
      next: topic => (this.topic = topic),
      error: error => this.fail(error),
    });
  }

  async add(added: File[]): Promise<void> {
    this.sent = false;
    const { files, error } = await addFiles(this.files, added);
    this.files = files;
    this.error = error;
  }

  remove(position: number): void {
    this.files = this.files.filter((_file, index) => index !== position);
  }

  send(): void {
    if (this.percent !== null || !this.files.length) return;
    this.error = '';
    this.percent = 0;
    concat(...this.files.map(file => defer(() => this.phone
      .sendFile(this.token, file, percent => (this.percent = percent))
      .pipe(tap(() => (this.files = this.files.filter(item => item !== file)))))))
      .pipe(finalize(() => (this.percent = null)))
      .subscribe({
        complete: () => (this.sent = true),
        error: error => this.fail(error),
      });
  }

  private fail(error: HttpErrorResponse): void {
    this.error = error.error?.mensaje || GENERIC_ERROR;
    this.finished = error.status === 410 || error.status === 409;
  }
}
