
import { spawn } from 'child_process';

// Funkcja eksportowana, aby można ją było wywołać z innego modułu
export function runCcexp(args) {
  console.log('Uruchamianie ccexp...');
  if (args.length > 0) {
    console.log(`Przekazywane argumenty: ${args.join(' ')}`);
  }

  // Używamy 'npx.cmd' w systemie Windows, a 'shell: true' zapewnia jego poprawne wykonanie.
  const command = 'npx';
  const commandArgs = ['ccexp@latest', ...args];

  const ccexpProcess = spawn(command, commandArgs, {
    stdio: 'inherit', // Kluczowe dla działania interaktywnego interfejsu użytkownika
    shell: true       // Pomaga w uruchamianiu plików .cmd w systemie Windows
  });

  ccexpProcess.on('close', (code) => {
    // Nowa linia, aby oddzielić wyjście od monitu powłoki
    console.log();
    if (code !== 0) {
      console.log(`Proces ccexp zakończył się z kodem: ${code}`);
    } else {
      console.log('Proces ccexp zakończony pomyślnie.');
    }
  });

  ccexpProcess.on('error', (err) => {
    console.error('Nie udało się uruchomić procesu ccexp:', err);
  });
}
