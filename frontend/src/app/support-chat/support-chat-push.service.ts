import { Injectable } from '@angular/core';
import { firstValueFrom } from 'rxjs';

import { SupportChatService, SupportPushDevice } from './support-chat.service';

const WORKER_URL = '/support-chat-sw.js';

/**
 * unavailable: el navegador o la suite no los tienen; ios-install: falta agregar
 * la suite a la pantalla de inicio; blocked: la persona negó el permiso.
 */
export type SupportPushState = 'unavailable' | 'ios-install' | 'off' | 'on' | 'blocked';

/** Avisos de este equipo con la suite cerrada. */
@Injectable({ providedIn: 'root' })
export class SupportChatPushService {
  state: SupportPushState = 'unavailable';
  busy = false;
  error = '';
  /** El servidor mandó un aviso de prueba al activar. */
  testSent = false;

  private publicKey = '';
  private registration?: ServiceWorkerRegistration;
  private endpoint = '';

  constructor(private readonly chat: SupportChatService) {}

  get isPhone(): boolean {
    return window.matchMedia('(pointer: coarse)').matches;
  }

  /** Prepara el equipo y, si ya tenía avisos, los liga a la cuenta que entró. */
  async start(publicKey: string | null): Promise<void> {
    this.state = 'unavailable';
    this.testSent = false;
    this.error = '';
    if (!publicKey || !window.isSecureContext) return;
    this.publicKey = publicKey;
    if (!('serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window)) {
      // En iPhone estas funciones solo existen al abrir desde la pantalla de inicio.
      if (this.isIos()) this.state = 'ios-install';
      return;
    }
    try {
      await navigator.serviceWorker.register(WORKER_URL);
      this.registration = await navigator.serviceWorker.ready;
      let subscription = await this.registration.pushManager.getSubscription();
      if (subscription && !this.usesCurrentKey(subscription)) {
        await subscription.unsubscribe();
        subscription = null;
      }
      if (subscription && Notification.permission === 'granted') {
        await this.save(subscription, false);
        this.state = 'on';
      } else {
        this.state = Notification.permission === 'denied' ? 'blocked' : 'off';
      }
    } catch {
      this.state = this.registration ? 'off' : 'unavailable';
    }
  }

  /** Debe llamarse desde un toque: iPhone no pide el permiso de otra forma. */
  async enable(): Promise<void> {
    if (this.busy || !this.registration) return;
    this.busy = true;
    this.error = '';
    try {
      const permission = await Notification.requestPermission();
      if (permission !== 'granted') {
        this.state = permission === 'denied' ? 'blocked' : 'off';
        return;
      }
      const subscription = await this.registration.pushManager.subscribe({
        userVisibleOnly: true, applicationServerKey: this.decodeKey(),
      });
      this.testSent = await this.save(subscription, true);
      this.state = 'on';
      if (!this.testSent) {
        this.error = 'Este equipo quedó registrado, pero no salió el aviso de prueba.';
      }
    } catch {
      this.error = 'No se pudieron activar los avisos. Inténtalo de nuevo.';
    } finally {
      this.busy = false;
    }
  }

  async disable(): Promise<void> {
    if (this.busy) return;
    this.busy = true;
    this.error = '';
    try {
      const subscription = await this.registration?.pushManager.getSubscription();
      await firstValueFrom(this.chat.removeDevice(this.endpoint));
      await subscription?.unsubscribe();
      this.endpoint = '';
      this.testSent = false;
      this.state = 'off';
    } catch {
      this.error = 'No se pudieron desactivar los avisos. Inténtalo de nuevo.';
    } finally {
      this.busy = false;
    }
  }

  /** Al cerrar sesión a propósito. Se llama antes de borrar el token. */
  forget(): void {
    if (!this.endpoint) return;
    this.chat.removeDevice(this.endpoint).subscribe({ error: () => undefined });
    this.endpoint = '';
  }

  private async save(subscription: PushSubscription, confirm: boolean): Promise<boolean> {
    const { endpoint, keys } = subscription.toJSON();
    const device: SupportPushDevice = {
      endpoint: endpoint ?? '', p256dh: keys?.['p256dh'] ?? '', auth: keys?.['auth'] ?? '', confirm,
    };
    const delivered = await firstValueFrom(this.chat.registerDevice(device));
    this.endpoint = device.endpoint;
    return delivered;
  }

  private usesCurrentKey(subscription: PushSubscription): boolean {
    const used = subscription.options.applicationServerKey;
    if (!used) return true;
    const current = this.decodeKey();
    const bytes = new Uint8Array(used);
    return bytes.length === current.length && bytes.every((byte, index) => byte === current[index]);
  }

  private decodeKey(): Uint8Array {
    const text = atob(this.publicKey.replace(/-/g, '+').replace(/_/g, '/'));
    return Uint8Array.from(text, char => char.charCodeAt(0));
  }

  private isIos(): boolean {
    // iPad se presenta como Mac; solo el iPad tiene pantalla táctil.
    return /iPhone|iPad|iPod/.test(navigator.userAgent)
      || (navigator.userAgent.includes('Macintosh') && navigator.maxTouchPoints > 1);
  }
}
