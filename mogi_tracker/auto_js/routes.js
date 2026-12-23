// Works out where a route starts. The map only names its finish, but it's centred halfway between the two, so how far
// the name is from the centre gives the start. All of these numbers were measured from 25 recorded maps.

// Where each track is on the full world map, in pixels of a 1280x720 picture.
const SPOTS = {
  "Acorn Heights": [638.2, 64.4],
  "Boo Cinema": [758.9, 113.2],
  "Bowser's Castle": [432.2, 120.2],
  "Dry Bones Burnout": [536, 120.1],
  "Toad's Factory": [542.8, 249.8],
  "Airship Fortress": [324.9, 225],
  "Mario Circuit": [645.9, 194.9],
  "Dandelion Depths": [747, 264.8],
  "Starview Peak": [850.3, 167.6],
  "Sky-High Sundae": [949.2, 248.1],
  "Wario Shipyard": [959.2, 396.7],
  "DK Pass": [847.4, 314.8],
  "Cheep Cheep Falls": [755.2, 383],
  "Moo Moo Meadows": [640.1, 304.8],
  "Choco Mountain": [531.3, 379.3],
  "Peach Stadium": [639.8, 418.5],
  "Wario Stadium": [426, 308.9],
  "Shy Guy Bazaar": [310.1, 367.5],
  "Mario Bros Circuit": [400.1, 442.3],
  "Desert Hills": [303.6, 520.5],
  "Crown City": [534.4, 526.6],
  "Whistlestop Summit": [407.3, 597.3],
  "DK Spaceport": [544.3, 631.7],
  "Faraway Oasis": [750.6, 510.9],
  "Salty Salty Speedway": [852.7, 451.8],
  "Peach Beach": [952.6, 515.1],
  "Great ? Block Ruins": [879.1, 602.8],
  "Koopa Troopa Beach": [636.8, 607.2],
  "Dino Dino Jungle": [770.8, 652.1],
  "Rainbow Road": [640, 525],
};
// The tracks each one can be reached from, copied from mogi_tracker/routes.py. tests/test_auto_page.py checks they match.
export const STARTS = {
  "Acorn Heights": ["Mario Circuit", "Boo Cinema", "Dandelion Depths", "Dry Bones Burnout", "Toad's Factory"],
  "Airship Fortress": ["Wario Stadium", "Bowser's Castle", "Toad's Factory", "Dry Bones Burnout", "Shy Guy Bazaar"],
  "Boo Cinema": ["Dandelion Depths", "Starview Peak", "Dry Bones Burnout", "Acorn Heights", "Mario Circuit"],
  "Bowser's Castle": ["Toad's Factory", "Wario Stadium", "Dry Bones Burnout", "Choco Mountain", "Mario Circuit", "Airship Fortress"],
  "Cheep Cheep Falls": ["Sky-High Sundae", "Peach Stadium", "Salty Salty Speedway", "Faraway Oasis", "DK Pass", "Choco Mountain", "Starview Peak", "Moo Moo Meadows", "Wario Shipyard", "Dandelion Depths"],
  "Choco Mountain": ["Moo Moo Meadows", "Crown City", "Whistlestop Summit", "Shy Guy Bazaar", "Cheep Cheep Falls", "Toad's Factory", "Bowser's Castle", "Peach Stadium", "Mario Bros Circuit", "Wario Stadium"],
  "Crown City": ["Mario Bros Circuit", "Faraway Oasis", "Whistlestop Summit", "DK Spaceport", "Desert Hills", "Wario Stadium", "Koopa Troopa Beach", "Moo Moo Meadows", "Peach Stadium", "Choco Mountain"],
  "Dandelion Depths": ["Cheep Cheep Falls", "Moo Moo Meadows", "Starview Peak", "Sky-High Sundae", "DK Pass", "Mario Circuit", "Toad's Factory", "Boo Cinema", "Acorn Heights"],
  "Desert Hills": ["Shy Guy Bazaar", "DK Spaceport", "Whistlestop Summit", "Mario Bros Circuit", "Crown City"],
  "DK Pass": ["Starview Peak", "Cheep Cheep Falls", "Sky-High Sundae", "Wario Shipyard", "Salty Salty Speedway", "Dandelion Depths", "Moo Moo Meadows"],
  "DK Spaceport": ["Whistlestop Summit", "Crown City", "Koopa Troopa Beach"],
  "Dino Dino Jungle": ["Salty Salty Speedway", "Koopa Troopa Beach", "Faraway Oasis", "Great ? Block Ruins", "Peach Beach"],
  "Dry Bones Burnout": ["Boo Cinema", "Acorn Heights", "Toad's Factory", "Bowser's Castle", "Wario Stadium", "Moo Moo Meadows", "Mario Circuit", "Airship Fortress"],
  "Faraway Oasis": ["Koopa Troopa Beach", "Peach Beach", "Salty Salty Speedway", "Dino Dino Jungle", "Great ? Block Ruins", "Peach Stadium", "Cheep Cheep Falls", "Crown City"],
  "Great ? Block Ruins": ["Dino Dino Jungle", "Peach Beach", "Salty Salty Speedway", "Faraway Oasis"],
  "Koopa Troopa Beach": ["Great ? Block Ruins", "Dino Dino Jungle", "Faraway Oasis", "Peach Stadium", "Desert Hills", "Whistlestop Summit", "Crown City", "DK Spaceport"],
  "Mario Bros Circuit": ["Shy Guy Bazaar", "DK Spaceport", "Desert Hills", "Crown City", "Whistlestop Summit", "Choco Mountain", "Wario Stadium", "Toad's Factory"],
  "Mario Circuit": ["Acorn Heights", "Starview Peak", "Dandelion Depths", "Boo Cinema", "Toad's Factory", "Bowser's Castle", "Moo Moo Meadows", "Dry Bones Burnout"],
  "Moo Moo Meadows": ["Choco Mountain", "Toad's Factory", "Crown City", "Mario Circuit", "Dandelion Depths", "Dry Bones Burnout", "Peach Stadium", "Cheep Cheep Falls", "DK Pass"],
  "Peach Beach": ["Wario Shipyard", "Faraway Oasis", "Dino Dino Jungle", "Great ? Block Ruins", "Salty Salty Speedway"],
  "Peach Stadium": ["Mario Circuit", "Moo Moo Meadows", "Toad's Factory", "DK Spaceport", "Koopa Troopa Beach", "Faraway Oasis", "Cheep Cheep Falls", "Choco Mountain", "Crown City"],
  "Rainbow Road": ["Peach Stadium"],
  "Salty Salty Speedway": ["Peach Beach", "Sky-High Sundae", "Wario Shipyard", "Faraway Oasis", "Dino Dino Jungle", "Great ? Block Ruins", "Cheep Cheep Falls", "DK Pass"],
  "Shy Guy Bazaar": ["Desert Hills", "Mario Bros Circuit", "Wario Stadium", "Choco Mountain", "Airship Fortress"],
  "Sky-High Sundae": ["Starview Peak", "DK Pass", "Wario Shipyard", "Dandelion Depths"],
  "Starview Peak": ["DK Pass", "Wario Shipyard", "Cheep Cheep Falls", "Dandelion Depths", "Mario Circuit", "Sky-High Sundae", "Boo Cinema"],
  "Toad's Factory": ["Choco Mountain", "Mario Bros Circuit", "Wario Stadium", "Airship Fortress", "Dandelion Depths", "Dry Bones Burnout", "Moo Moo Meadows", "Acorn Heights", "Mario Circuit", "Peach Stadium", "Bowser's Castle"],
  "Wario Shipyard": ["Sky-High Sundae", "DK Pass", "Starview Peak", "Salty Salty Speedway", "Cheep Cheep Falls", "Peach Beach"],
  "Wario Stadium": ["Shy Guy Bazaar", "Mario Bros Circuit", "Crown City", "Airship Fortress", "Dry Bones Burnout", "Choco Mountain", "Bowser's Castle", "Toad's Factory"],
  "Whistlestop Summit": ["Crown City", "Mario Bros Circuit", "Desert Hills", "Choco Mountain", "DK Spaceport"],
};
const CENTRE = [1006, 360];
// The map is zoomed so the route fits the screen's width or height, whichever is tighter: 1 / (start + rate * distance).
const FIT_WIDTH = [0.1395, 0.00228], FIT_HEIGHT = [0.1443, 0.00223];
// A mogi's map is smaller than single player's, because the player list is next to it.
const MOGI_ZOOM = 0.685;
// How far the name is from its track, and how much of that grows with the zoom. It's on the side the road isn't: below the
// track if the road comes from above.
const NAME_ABOVE = [27.6, 28.9], NAME_BELOW = [45.7, 18.4];
// In pixels. The routes measured were at most 10 off.
const CLOSE_ENOUGH = 30;
// Two starts can nearly fit, like Moo Moo Meadows and Mario Circuit to Peach Stadium, whose names are 10 apart. It's better to
// ask than to save the wrong route.
const CLEARLY_APART = 5;

// Where the name of the route from `name` to `finish` is on the map.
export function nameSpot(name, finish) {
  const across = SPOTS[finish][0] - SPOTS[name][0], down = SPOTS[finish][1] - SPOTS[name][1];
  const fit = ([start, rate], distance) => start + rate * Math.abs(distance);
  const zoom = MOGI_ZOOM / Math.max(fit(FIT_WIDTH, across), fit(FIT_HEIGHT, down));
  const side = down > 0 ? NAME_BELOW[0] + NAME_BELOW[1] * zoom : -NAME_ABOVE[0] - NAME_ABOVE[1] * zoom;
  return [CENTRE[0] + (zoom * across) / 2, CENTRE[1] + (zoom * down) / 2 + side];
}

// The start of the route to `finish`, whose name's middle is at x, y. Null if it isn't clear.
export function findStart(finish, x, y) {
  if (!STARTS[finish]) return null;
  const distance = (name) => { const spot = nameSpot(name, finish); return Math.hypot(x - spot[0], y - spot[1]); };
  const [best, next] = STARTS[finish].map((name) => ({ name, off: distance(name) })).sort((a, b) => a.off - b.off);
  return best.off <= CLOSE_ENOUGH && (!next || next.off >= 2 * best.off + CLEARLY_APART) ? best.name : null;
}
