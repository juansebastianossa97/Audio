import { Host, Button } from '@expo/ui';
export function Action({ title, onPress, disabled = false }: { title: string; onPress: () => void; disabled?: boolean }) {
  return <Host matchContents style={{ minHeight: 44 }}><Button label={title} onPress={onPress} disabled={disabled} /></Host>;
}
