# Jarvis Phase 2: Command Design

## Voice Command Grammar
- Wake word: "jarvis"
- Command structure: [wake_word] [action] [object/modifier]
- Entity extraction maps for numbers, directions, applications

## 13 Command Categories
1. Window operations
2. Audio controls
3. Workspace navigation
4. Application launching
5. System settings
6. etc.

## Entity Extraction Maps
- Number entities: 1-9, 1-12, 1-20
- Direction entities: up, down, left, right
- Application names: terminal, browser, etc.

## Command-to-omarchy Mapping Table
| Voice Command | omarchy Command |
|--------------|----------------|
| jarvis volume up | audio volume raise |
| jarvis workspace 3 | workspaces workspace 3 |
| etc. | etc. |
