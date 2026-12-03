import type { Metadata } from 'next';
import './styles.css';

export const metadata: Metadata = {
  title: 'Evaluation Replay',
  description: 'Inspect the evidence and decisions behind candidate evaluations.',
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang='en'><body>{children}</body></html>;
}
