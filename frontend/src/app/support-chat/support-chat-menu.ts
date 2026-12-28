import { PurchaseRequisitionMenuGroup } from '../purchase-requisitions/purchase-requisition-menu';

export const SUPPORT_CHAT_MENU_ITEM = {
  label: 'Chat con Sistemas',
  path: '/main/chat-sistemas',
};

/** Agrega el chat al final del menú Tickets; devuelve el mismo arreglo si no cambia. */
export function withSupportChatMenuItem(
  menuItems: PurchaseRequisitionMenuGroup[],
): PurchaseRequisitionMenuGroup[] {
  const index = menuItems.findIndex(item => item.label === 'Tickets');
  const submenu = menuItems[index]?.submenu ?? [];
  if (index < 0 || submenu.some(item => item.path === SUPPORT_CHAT_MENU_ITEM.path)) {
    return menuItems;
  }
  const next = [...menuItems];
  next[index] = { ...menuItems[index], submenu: [...submenu, SUPPORT_CHAT_MENU_ITEM] };
  return next;
}
