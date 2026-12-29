import { HttpClient, HttpEventType, HttpResponse } from '@angular/common/http';
import { Observable } from 'rxjs';
import { filter, map, tap } from 'rxjs/operators';

const MAX_FILES = 5;
const MAX_IMAGE_MB = 20;
const MAX_VIDEO_MB = 50;

export interface FileSelection {
  files: File[];
  error: string;
}

/** Suma a la lista lo que se puede mandar y dice qué pasó con lo demás. */
export async function addFiles(current: File[], added: File[]): Promise<FileSelection> {
  const files = [...current];
  let error = '';
  for (const file of added) {
    const isVideo = file.type.startsWith('video/');
    const limit = isVideo ? MAX_VIDEO_MB : MAX_IMAGE_MB;
    if (!isVideo && !file.type.startsWith('image/')) {
      error = 'Solo se pueden mandar fotos o videos.';
    } else if (file.size > limit * 1024 ** 2) {
      error = `${isVideo ? 'El video' : 'La foto'} pesa más de ${limit} MB.`
        + (isVideo ? ' Manda uno más corto.' : '');
    } else if (files.length >= MAX_FILES) {
      error = `Puedes mandar hasta ${MAX_FILES} archivos a la vez.`;
    } else {
      const copy = await copyFile(file);
      if (copy) files.push(copy);
      else error = `No se pudo leer ${file.name}. Guárdalo en el celular y elígelo otra vez.`;
    }
  }
  return { files, error };
}

/** Android puede retirar el permiso de lectura antes de enviar: se lee al elegirlo. */
async function copyFile(file: File): Promise<File | null> {
  try {
    return new File([await file.arrayBuffer()], file.name, { type: file.type });
  } catch {
    return null;
  }
}

export function newClientId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
}

const fileIds = new WeakMap<File, string>();

/** Reintentar un archivo conserva su identificador: el servidor no lo duplica. */
export function fileClientId(file: File): string {
  const id = fileIds.get(file) ?? newClientId();
  fileIds.set(file, id);
  return id;
}

export function uploadFile<T>(
  http: HttpClient, url: string, file: File, fields: Record<string, string>,
  onProgress: (percent: number) => void,
): Observable<T | null> {
  const form = new FormData();
  Object.entries(fields).forEach(([name, value]) => form.set(name, value));
  form.set('file', file);
  return http.post<T>(url, form, { observe: 'events', reportProgress: true }).pipe(
    tap(event => {
      if (event.type === HttpEventType.UploadProgress && event.total) {
        onProgress(Math.round(100 * event.loaded / event.total));
      }
    }),
    filter((event): event is HttpResponse<T> => event.type === HttpEventType.Response),
    map(response => response.body),
  );
}
