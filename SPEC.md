Act as a Senior Full-Stack Developer specializing in Python (FastAPI) and Vanilla JavaScript.
Your task is to create a real-time Multiplayer Snake Game using WebSockets.

You must provide EXACTLY two complete, ready-to-run files:

1. `main.py` (Backend using FastAPI)
2. `index.html` (Frontend using Vanilla HTML, CSS, and JS, with no build tools)

TECHNICAL RULES AND ARCHITECTURE:

- Backend: FastAPI, Uvicorn, and FastAPI's native WebSockets. The server must manage the global state for multiple isolated Rooms.
- Frontend: A single file using the native `new WebSocket()` API and `<canvas>` for rendering.
- Communication: The server is the "Source of Truth" for Apples, Colors, and Scores. The client manages its own movement (array of body positions) and sends its state to the server every "tick" (e.g., 150ms). The server broadcasts the complete room state to all connected clients.

GAMEPLAY AND BUSINESS RULES:

1. Room System:
   - The initial screen must ask for 3 inputs: "Player Name", a button to "Create New Room" (generates a random 4-letter code), and an input/button to "Join Existing Room".
   - The WebSocket URL must follow this format: `/ws/{room_code}/{player_name}`.

2. Player Identification & Colors:
   - The server must hold a predefined list of CSS colors (e.g., red, blue, green, purple, orange, etc.).
   - When a player joins a room, the server assigns them a color that is NOT CURRENTLY IN USE in that room. If they disconnect, the color becomes available again.

3. Shared Apples:
   - The server manages an array of apples `[[x, y], [x, y]]` for each room.
   - The server MUST have an asynchronous background task (e.g., `asyncio.create_task` with `asyncio.sleep`) that spawns a new apple in a random empty coordinate every 3 seconds, regardless of how many apples are already on the screen.
   - When a snake's head hits an apple, the client notifies the server (or the server detects it). The apple is removed from the global list, the snake grows (the client doesn't pop the tail on that tick), and the player's score increases by 1.

4. No Collision (Easy Mode):
   - There is NO "Game Over" for hitting walls, your own body, or other players' bodies.
   - Screen Wrap-around (Pac-Man effect): If a snake goes off one edge of the canvas, it must reappear on the opposite edge.

5. Win Condition & Confetti:
   - The first player to reach a size/score of 10 wins the match.
   - When someone wins, the server emits a "Game Over" event.
   - The frontend of ALL players in that room must pause the game loop, display a large "[Player Name] Wins!" text in the center of the canvas, and trigger a confetti animation.
   - You MUST import and use the `canvas-confetti` library via CDN for the animation: `https://cdn.jsdelivr.net/npm/canvas-confetti@1.6.0/dist/confetti.browser.min.js`.

LAYOUT AND UI/UX RULES:

- The interface must have a clean, modern, and centered design using CSS Flexbox or Grid.
- Login/Menu Screen: Must appear first, centered on the screen, with styled inputs and clear buttons.
- Game Screen:
  - The game `<canvas>` (recommend 600x600px) must be centered.
  - The ROOM CODE must be prominently displayed on the screen during gameplay (e.g., a header saying "Room: ABCD") so the user can easily share it with friends.
  - The Scoreboard must be positioned to the side (left/right) or in a fixed top panel, ensuring it NEVER pushes the canvas down as new players join.
  - The Scoreboard must update in real-time, showing the Player's Name and Score.
  - CRITICAL UI RULE: The text for each player's name/score on the scoreboard MUST match the specific color assigned to their snake by the server.

SUGGESTED DATA STRUCTURE FOR THE SERVER:
`rooms = { "ROOM_CODE": { "players": { "player_name": {"body": [[x,y]], "color": "red", "score": 0} }, "apples": [[x,y], [x,y]] } }`

Please generate clean, commented code that is ready to execute with `uvicorn main:app --reload`.
