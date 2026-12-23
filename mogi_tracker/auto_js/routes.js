// Works out where a route starts. The map only names its finish, but it's centred halfway between the two, so how far
// the name is from the centre gives the start.

// Where each track is on the full world map, in pixels of a 1280x720 picture.
const SPOTS = {
  "Acorn Heights": [638, 70],
  "Boo Cinema": [765, 108],
  "Bowser's Castle": [428, 128],
  "Dry Bones Burnout": [530, 127],
  "Toad's Factory": [537, 257],
  "Airship Fortress": [318, 235],
  "Mario Circuit": [645, 198],
  "Dandelion Depths": [748, 272],
  "Starview Peak": [857, 173],
  "Sky-High Sundae": [957, 260],
  "Wario Shipyard": [970, 405],
  "DK Pass": [855, 325],
  "Cheep Cheep Falls": [755, 390],
  "Moo Moo Meadows": [640, 310],
  "Choco Mountain": [525, 385],
  "Peach Stadium": [640, 440],
  "Wario Stadium": [418, 320],
  "Shy Guy Bazaar": [298, 378],
  "Mario Bros Circuit": [393, 455],
  "Desert Hills": [292, 535],
  "Crown City": [530, 543],
  "Whistlestop Summit": [400, 610],
  "DK Spaceport": [405, 690],
  "Faraway Oasis": [752, 528],
  "Salty Salty Speedway": [858, 465],
  "Peach Beach": [962, 533],
  "Great ? Block Ruins": [885, 615],
  "Koopa Troopa Beach": [640, 615],
  "Dino Dino Jungle": [760, 680],
  "Rainbow Road": [530, 440],
};
// The tracks each one can be reached from, copied from mogi_tracker/routes.py. tests/test_auto_page.py checks they match.
const STARTS = {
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
// The name is this far above its track.
const NAME_ABOVE = 77;
// How much larger the map is here than the full world map.
const ZOOM = 1.5;
// In pixels. The closest two possible starts for one finish are 120 apart.
const CLOSE_ENOUGH = 60;

// The start of the route to `finish`, whose name's middle is at x, y. Null if it isn't clear.
export function findStart(finish, x, y) {
  if (!STARTS[finish]) return null;
  const across = 2 * (CENTRE[0] - x), down = 2 * (CENTRE[1] - y - NAME_ABOVE);
  const [best, next] = STARTS[finish]
    .map((name) => ({
      name,
      off: Math.hypot(across - ZOOM * (SPOTS[name][0] - SPOTS[finish][0]), down - ZOOM * (SPOTS[name][1] - SPOTS[finish][1])),
    }))
    .sort((a, b) => a.off - b.off);
  return best.off <= CLOSE_ENOUGH && (!next || next.off >= 2 * best.off) ? best.name : null;
}
