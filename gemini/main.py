import asyncio
import random
import string
import json
from typing import Dict, List, Optional
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

app = FastAPI()

# Store connected clients and game state
# Structure:
# rooms = {
#     "ROOM_CODE": {
#         "players": {
#             "player_name": {
#                 "body": [[x, y]], 
#                 "color": "red", 
#                 "score": 0,
#                 "socket": WebSocket
#             }
#         },
#         "apples": [[x, y], [x, y]],
#         "task": asyncio.Task (optional, to cancel on empty)
#     }
# }
rooms: Dict[str, Dict] = {}

# Predefined colors
COLORS = [
    "#FF0000", # Red
    "#0000FF", # Blue
    "#008000", # Green
    "#800080", # Purple
    "#FFA500", # Orange
    "#00FFFF", # Cyan
    "#FF00FF", # Magenta
    "#FFFF00", # Yellow
    "#4B0082", # Indigo
    "#00FF00", # Lime
]

GRID_SIZE = 20 # Assuming 600x600 canvas / 30px blocks or similar. 
# Spec suggests 600x600. Let's say grid is 30x30 cells of 20px each? 
# Or 20x20 cells of 30px each. 
# Let's standardize on a logical grid coordinate system.
# The client controls rendering, but server needs to know boundaries for random apples if we want to be precise,
# OR we just use a logical grid (e.g. 0-29).
# Let's assume logical grid 0-29 (30x30 grid).
LOGICAL_WIDTH = 30
LOGICAL_HEIGHT = 30

def generate_room_code():
    return ''.join(random.choices(string.ascii_uppercase, k=4))

def get_available_color(room_players: Dict):
    used_colors = {p["color"] for p in room_players.values()}
    for color in COLORS:
        if color not in used_colors:
            return color
    return "#FFFFFF" # Fallback

async def apple_spawner(room_code: str):
    """Background task to spawn apples every 3 seconds."""
    try:
        while True:
            await asyncio.sleep(3)
            if room_code not in rooms:
                break
            
            # Try to find a valid empty coordinate (no apple, no snake body)
            for _ in range(10): # Try 10 times to find a spot
                x = random.randint(0, LOGICAL_WIDTH - 1)
                y = random.randint(0, LOGICAL_HEIGHT - 1)
                
                # Check collision with existing apples
                if [x, y] in rooms[room_code]["apples"]:
                    continue
                
                # Check collision with any snake body
                collision = False
                for p in rooms[room_code]["players"].values():
                    if [x, y] in p["body"]:
                        collision = True
                        break
                if collision:
                    continue
                    
                # Found valid spot
                rooms[room_code]["apples"].append([x, y])
                break
            
            # Broadcast update
            await broadcast_state(room_code)
    except asyncio.CancelledError:
        pass

async def broadcast_state(room_code: str, game_over_info: dict = None):
    if room_code not in rooms:
        return
    
    room = rooms[room_code]
    
    # Construct state object
    # We don't send the socket object obviously
    players_public = {}
    for name, p_data in room["players"].items():
        players_public[name] = {
            "body": p_data["body"],
            "color": p_data["color"],
            "score": p_data["score"]
        }
    
    state = {
        "type": "update",
        "players": players_public,
        "apples": room["apples"]
    }
    
    if game_over_info:
        state["type"] = "game_over"
        state["winner"] = game_over_info["winner"]

    # Send to all
    to_remove = []
    for name, p_data in room["players"].items():
        ws = p_data["socket"]
        try:
            await ws.send_json(state)
        except Exception:
            to_remove.append(name)
            
    # Cleanup disconnected sockets found during broadcast (rare but possible)
    # Usually handled by endpoint exception
    for name in to_remove:
        # cleanup handled in endpoint
        pass

@app.get("/")
async def get():
    return FileResponse("index.html")

@app.websocket("/ws/{room_code}/{player_name}")
async def websocket_endpoint(websocket: WebSocket, room_code: str, player_name: str):
    await websocket.accept()
    
    room_code = room_code.upper()
    
    # Create room if not exists
    if room_code not in rooms:
        rooms[room_code] = {
            "players": {},
            "apples": [],
            "task": asyncio.create_task(apple_spawner(room_code))
        }
    
    room = rooms[room_code]
    
    # Assign color
    color = get_available_color(room["players"])
    
    # Initialize player
    # Start in middle-ish
    start_x = random.randint(5, LOGICAL_WIDTH - 6)
    start_y = random.randint(5, LOGICAL_HEIGHT - 6)
    
    room["players"][player_name] = {
        "socket": websocket,
        "body": [[start_x, start_y]], # Head
        "color": color,
        "score": 0
    }
    
    try:
        while True:
            data = await websocket.receive_json()
            # Expecting {"body": [[x,y], ...]}
            
            if "body" in data:
                room["players"][player_name]["body"] = data["body"]
                
                # Check Apple Collision
                # Head is first element
                head = data["body"][0]
                apples = room["apples"]
                
                # Check collision with any apple
                # Using simple list iteration.
                # If collision, remote apple, increment score, notify client (via broadcast)
                
                apple_index = -1
                for i, apple in enumerate(apples):
                    if apple[0] == head[0] and apple[1] == head[1]:
                        apple_index = i
                        break
                
                if apple_index != -1:
                    apples.pop(apple_index)
                    print(f"Player {player_name} ate apple at {head}")
                    room["players"][player_name]["score"] += 1
                    
                    # Check Win Condition
                    if room["players"][player_name]["score"] >= 10:
                        await broadcast_state(room_code, game_over_info={"winner": player_name})
                        # Reset scores? Or just let them keep playing / refresh?
                        # Spec says "Frontend... must pause...". 
                        # We will just verify the win.
                        
                # Broadcast state happens on every tick received? 
                # If we have many players, this might be N * N messages per tick.
                # Spec: "The server broadcast the complete room state to all connected clients."
                # It doesn't say "periodically". It says "server is source of truth".
                # Doing it on every receive ensures low latency update for that player's move.
                await broadcast_state(room_code)
                
    except WebSocketDisconnect:
        del room["players"][player_name]
        if not room["players"]:
            # Cancel spawner task
            if "task" in room:
                room["task"].cancel()
            del rooms[room_code]
        else:
            await broadcast_state(room_code)
