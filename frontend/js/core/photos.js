// The photographs of the interface. They are symbols: none of them shows the plant whose data is on the page. Full credits: /photos/CREDITS.md
export const PHOTOS = { // name of the file: what it shows, who made it, licence, source
  refinery: ["Refinery at dusk", "PxHere", "CC0", "https://pxhere.com/en/photo/887860"],
  vessels: ["Copper kettles", "PxHere", "CC0", "https://pxhere.com/en/photo/826489"],
  tanks: ["Steel tanks in a new plant", "PEO ACWA", "CC BY 2.0", "https://commons.wikimedia.org/wiki/File:Blue_Grass_Chemical_Agent-Destruction_Pilot_Plant_Control_and_Support_Building_(6082946912).jpg"],
  charging: ["Inside an empty gas tank", "Thinfourth", "CC0", "https://commons.wikimedia.org/wiki/File:Liquid_natural_gas_membrane_tank.jpg"],
  heating: ["Ladle in a steel mill", "PxHere", "CC0", "https://pxhere.com/en/photo/1376074"],
  reaction: ["Tank in a test chamber", "NASA, Bridget Caswell", "public domain", "https://images.nasa.gov/details/GRC-2019-C-10653"],
  cooling: ["Ice on a test body", "NASA, Jordan Salkin", "public domain", "https://images.nasa.gov/details/GRC-2023-C-02135"],
  finishing: ["Filling machine in a brewery", "shankar s.", "CC BY 2.0", "https://commons.wikimedia.org/wiki/File:Top_view_of_one_of_the_massive_stainless_steel_vats_in_the_brewery_(27822980161).jpg"],
  archive: ["Port wine barrels in a warehouse", "Ken & Nyetta", "CC BY 2.0", "https://commons.wikimedia.org/wiki/File:Port_wine_barrels_at_the_Croft_warehouse_in_Nova_Vila_de_Gaia_-_Apr_2011.jpg"],
  laboratory: ["Flasks in a laboratory", "PxHere", "CC0", "https://pxhere.com/en/photo/758890"],
  flame: ["Turbine blade in a burner flame", "NASA", "public domain", "https://images.nasa.gov/details/GRC-1975-C-01372"],
  sparks: ["Welding sparks", "U.S. Navy, Tim Godbee", "public domain", "https://commons.wikimedia.org/wiki/File:US_Navy_120209-N-SK590-014_ull_Maintenance_Technician_2nd_Class_Ben_Vigness_welds_scrap_metal_aboard_the_Nimitz-class_aircraft_carrier_USS_Abraham.jpg"],
  pipes: ["Pipes of a central process system", "NASA, Sara Lowthian-Hanna", "public domain", "https://images.nasa.gov/details/GRC-2023-C-11347"],
  fan: ["Fan of a wind tunnel", "NASA", "public domain", "https://images.nasa.gov/details/GRC-1979-C-00404"],
  press: ["Newspaper printing press", "Harrison Keely", "CC BY 4.0", "https://commons.wikimedia.org/wiki/File:The_910_ton_printing_presses_at_the_Las_Vegas_Review-Journal_were_the_largest_in_the_world_when_installed_in_2000.jpg"],
  hatch: ["Door of a vacuum chamber", "NASA, Ed Whitman", "public domain", "https://images.nasa.gov/details/xrcf-door-closing-on-imap"],
  handwheel: ["Valve wheel", "PxHere", "CC0", "https://pxhere.com/en/photo/1349460"],
  hall: ["Hall of an old foundry", "darkday", "CC BY 2.0", "https://commons.wikimedia.org/wiki/File:Milf_Abandoned_Foundry_(15432736812).jpg"],
  gauge: ["Old pressure gauge", "PxHere", "CC0", "https://pxhere.com/en/photo/745884"],
  glow: ["Burner heating a metal rod", "NASA", "public domain", "https://images.nasa.gov/details/GRC-2015-C-02883"],
};
const PLACE = new URL("../../photos/", import.meta.url).pathname; // next to this script, with the same version in its address
/** size: "" for 1920 pixels, "-s" for 960, "-heat" for the heat picture. */
export const photo = (name, size = "") => `${PLACE}${name}${size}.jpg`;

/** The photo of a production phase. Phases with other names take the pictures in their order. */
const STAGES = ["charging", "heating", "reaction", "cooling", "finishing"];
const OTHER = { charg: 0, dos: 0, fill: 0, load: 0, heat: 1, warm: 1, react: 2, mix: 2, hold: 2, ferment: 2, cool: 3, chill: 3, finish: 4, pack: 4, discharg: 4, transfer: 4 };
export function stagePhoto(name, index = 0, total = 5) {
  const text = String(name || "").toLowerCase(), hit = Object.keys(OTHER).sort((a, b) => b.length - a.length).find((k) => text.includes(k));
  return STAGES[hit ? OTHER[hit] : Math.max(0, Math.min(4, Math.round((index / Math.max(1, total - 1)) * 4)))];
}
