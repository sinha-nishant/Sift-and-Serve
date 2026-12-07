import './App.css'


import '@mantine/core/styles.css';

import { AppShell, MantineProvider } from '@mantine/core';
import Streak from './streak';

export default function App() {
  return <MantineProvider defaultColorScheme='light'>{
      <AppShell style={{ height: '100vh' }}>
        <Streak />
      </AppShell>
    }</MantineProvider>;
}