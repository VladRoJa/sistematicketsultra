// Avisos del chat con Sistemas con la suite cerrada. No guarda páginas ni
// intercepta la red: la suite se sigue cargando siempre del servidor.
const CHAT_PATH = '/#/main/chat-sistemas';

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));

self.addEventListener('push', event => {
  let notice = {};
  try {
    notice = event.data.json();
  } catch {
    // Safari retira el permiso si llega un aviso y no se muestra nada.
  }
  event.waitUntil(self.registration.showNotification(notice.title || 'Chat con Sistemas', {
    body: notice.body || 'Hay algo nuevo en el chat.',
    icon: '/android-chrome-192x192.png',
    tag: notice.tag || 'chat',
    renotify: true,
    data: { conversationId: notice.conversation_id || null },
  }));
});

self.addEventListener('notificationclick', event => {
  event.notification.close();
  const { conversationId } = event.notification.data || {};
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    if (windows.length) {
      const target = windows.find(client => client.visibilityState === 'visible') || windows[0];
      target.postMessage({ type: 'support-chat-open', conversationId });
      await target.focus();
      return;
    }
    await self.clients.openWindow(CHAT_PATH + (conversationId ? `?asunto=${conversationId}` : ''));
  })());
});
