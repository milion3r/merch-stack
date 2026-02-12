#!/usr/bin/env node
import { Command } from 'commander';
import { runCcexp } from './explore.js';

const program = new Command();

program
  .name('claude-code')
  .description('Twój osobisty Claude Code CLI')
  .version('1.0.0');

program
  .command('explore')
  .description('Uruchamia interaktywny eksplorator konfiguracji ccexp')
  .allowUnknownOption() // Pozwala przekazać argumenty (--path, itp.) do ccexp
  .action((options, command) => {
    // Przekazujemy wszystkie dodatkowe, nieznane argumenty bezpośrednio do skryptu
    runCcexp(command.args);
  });

program.parse(process.argv);
