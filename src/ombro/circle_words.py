"""The 2,048 words a key's fingerprint phrase is made from (circle.fingerprint).

Fixed for good: two Ombros show the same phrase for the same key only while this list is the same,
so never change, add, remove or reorder a word. Plain, common English words, three to ten letters.
"""

WORDS = tuple(
    """
    abbey able above accent acid acorn acre active actor actual adapt admiral adobe adult advance advice
    aerial aerobic affair after again agent agile agree ahead aim air airport aisle alarm album alcove
    alert alien alley alloy almanac almond aloha alpine alto amazing amber amount ample amulet anchor
    angel angle animal ankle answer anthem antler anvil apex apple apricot april apron aqua arbor arcade
    arch archer archway arctic area arena argue arm armada armchair armour army aroma arrow art
    artichoke artist artwork ascent ash aspen asset asteroid astral atlas atom attic august aunt autumn
    avenue aviary avid avocado awake award axis baby back backpack bacon badge badger bag bagel bake
    baker bakery balance balcony ball ballad ballet balloon ballroom bamboo banana band bandana bandit
    banjo bank banner bannock barge barley barn baron barrel basalt base basil basin basket bassoon
    batch bath battery bay bazaar beach beacon bead beak beam bean beanie bear beard beast beat beauty
    beaver bed bee beech beef beetle beetroot begin bell bellhop below belt bench beret berry beyond
    bicycle big bike binder bindweed bingo birch bird biscuit bison bitter black blackbird blade blank
    blanket blaze blazer blend blimp blind blizzard block bloom blossom blue bluebell blueberry blush
    board boat bobcat bobsled body boil bold bolt bone bonfire bonsai bonus boogie book bookcase
    bookmark boot border boss bottle bottom boulder boulevard bounce bow bowl box boy bracelet brain
    bramble branch brass brave bread breadbox breakfast breeze brick bridge brief brigade bright brine
    brisk broad broccoli bronze brook broom brother brown brownie brush bubble bucket buckle buckwheat
    bud budget buffalo buggy bugle build bulb bull bulldog bumble bundle bungalow bunny bunting burger
    burrow burst bus bush butler butter buttercup button buzz cabbage cabin cable cactus cadet cafe
    cafeteria cage cake calico calm camel camellia camera camp campus canal canary candid candle candy
    cane cannon canoe canopy cantor canvas canyon cape caper capital captain car caramel caravan card
    cardigan cargo caribou carnival carol carousel carpet carrot cart carve cascade case cash cashew
    cashmere casserole castle cat catalog catch catfish cathedral catkin cattle cauldron cave cavern
    cedar ceiling celery cell cellar cello cement census century cereal chain chair chalet chalk chamber
    champion channel chant chapel chapter charcoal chariot charm chart chase cheap check cheddar cheek
    cheese cheetah chef cherry chess chest chestnut chicken chickpea chief chiffon child chime chimney
    chin chip chipmunk chive chocolate choice choir chorus chrome cicada cider cinder cinema cinnamon
    circle circus citizen citrus city civic clam clap clarinet classic clay clean clear clerk clever
    cliff cliffside climb clinic clip clipboard cloak clock cloud cloudy clover clown club coach coal
    coast coaster coat cobalt cobble cobra cobweb cockatoo cocoa coconut cocoon code coffee coin cold
    collar colour column comb comet comfort comic common compass compost condor console cook cookie cool
    copper coral cord core corn corner cornfield cosmic cottage cotton couch cougar council count
    country court courtyard cousin cover cow coyote crab cradle craft cranberry crane crater crayfish
    crayon cream creek crest crew cricket crimson crisp crocus crop croquet cross crossword crow crowd
    crown crumb crumble crust crystal cube cuckoo cup cupboard cupcake curry curtain curve cushion
    custom cycle cypress daffodil dahlia dairy daisy damp dance dancer dandelion dapper dark darling
    dart dashboard dawn day daybreak debut decade decimal deck deckchair decoy deep deer degree delight
    delta denim dentist depot derby desert design desk dessert detail dewdrop dial diamond diary diesel
    digit diner dinghy dingo dinner diploma director discus dish divine dock doctor dog doll dolphin
    dome domino donkey doodle door doorbell dormouse double doughnut dove downhill dragon dragonfly
    drama drawer dream dress drift driftwood drill drink drive drizzle drum drumbeat duck duckling duet
    dumpling dune dusk dust duty dynamo eagle early earnest earring earth easel east easter easy echo
    eclipse eden edge edition eel egg eggplant egret eight elbow elder elegant element elephant elevator
    eleven elixir elk elm ember emblem emerald empire empty encore energy engine enigma enjoy envelope
    epic equal equator era ermine errand escape essay estate estuary ethic evening evensong event
    evergreen exact exit exotic expert explorer eye fable fabric face fact factory fair fairway fairy
    falafel falcon family famous fan fancy fanfare farm farmer farmhouse farmland fast father fawn feast
    feather feline fence fern ferret ferry festival fiddle field fieldwork fiesta fifty fig figure film
    filter final finale finch finger fire firefly fireside fish fishbowl fist five fjord flag flagpole
    flame flamingo flannel flapjack flash flask flat flavour fleet flicker flint flipper float flock
    floor flora florist flour flower flowerpot fluffy fluid flute fly foam fog foggy fold folio folk
    fondue food foot footpath forecast forest forge fork format fort fortune forty fossil fountain four
    fox foxglove foxhole fragrant frame freckle freight fresco fresh friday friend frisbee frog frost
    frosty fruit fudge fuel fun funny fur fusion gable gadget gala galaxy galleon gallery gallop game
    garage garden gardener garlic garnet gate gauge gazebo gazelle gear gecko gem general gentle geyser
    giant gift ginger gingham giraffe girl glacier glad glade glass glider glimmer globe glove glow
    glowworm glue gnome goat goblet gold golden goldfish golf gondola good goose gopher gorilla gourd
    gown grace grain granite grant grape grass gravel gravity gravy great green grid griffin grill grin
    grizzly grocer grotto ground group grove guard guava guest guide guinea guitar gull gum gumboot
    gumdrop gusto habit haiku hair hairbrush half hall hallway halo hamlet hammer hamster hand handbag
    handle handy happy harbour hard harmony harp harvest hat hatchet haven hawk hayloft hazel hazelnut
    head headland heart heat heather hedge hedgehog height helium helmet hemlock hen herb heritage
    hermit hero heron hibiscus hickory highland hill hilltop hint hippo history hive hobby hockey
    holiday hollow holly home homestead honey honeybee honeydew hood hook hope hopper horizon horn
    hornet horse horseshoe host hotel hour hourglass house houseboat hub hug humble hummus hunter hurdle
    husky hut hyacinth ice iceberg icicle icon idea igloo iguana image impala inch index indigo infant
    ink inkwell inland inlet insect insight iris iron ironwork island isle ivory ivy jackal jacket
    jaguar jam jar jasmine jasper jaw jazz jeans jelly jellyfish jet jetty jewel jigsaw job jockey joke
    jolly journal journey joy jubilee judge juggler juice jukebox july jumbo jump june jungle junior
    juniper jupiter jury kale kangaroo kayak keen keepsake kelp kernel kestrel kettle key keyboard
    keyhole kid kind king kingdom kiosk kipper kit kitchen kite kitten kiwi knapsack knee knife knight
    knock knot koala kudos label lace ladder lady ladybird lagoon lake lamb lamp lamplight land landmark
    landscape lane lantern laptop large lark laser lasso late latitude laugh lava lavender lawn lawyer
    layer leaf lean leather ledger legend lemon lemonade lemur lens lentil leopard letter level liberty
    library lichen lid lifeboat light lilac lily lime limerick linden linen linnet lion lip liquid list
    little lively lizard llama load loaf lobster local lock locket locust lodge loft logic lollipop long
    longbow lookout loom loop lotion lotus loud lounge love loyal lucky lullaby lumber lunar lunch
    lunchbox lyric macaw machine mackerel magic magnet magpie mahogany mail mailbox major mallard
    mammoth mandarin mandolin mango manor mantle maple marathon marble march margin marigold marina
    marine market marmot marsh marvel mascot mask mason master match meadow meal meatball medal mellow
    melody melon member memory mentor menu merit merry mesa metal meteor middle midnight mild milk mill
    millpond mimosa mind mineral minnow mint minute miracle mirror mist mitten mixer mocha model modern
    modest mohair molasses moment monarch monday money monkey monsoon month moon moonbeam moorland moose
    morning morsel mosaic mosquito moss motel mother motif motor mountain mouse mouth movie mud muesli
    muffin mule mural museum mushroom music mustard mystic myth nail name napkin narrow nation native
    nature navy neat neck necklace nectar needle nephew nest net never new news newt nickel niece night
    nightcap nimble nine noble nomad noodle normal north nose note notebook nougat nova novel nugget
    number nurse nursery nut nutmeg oak oarsman oasis oat oatmeal object oboe ocean octave october
    octopus odd odyssey office offshore oilcloth olive omelet onion onyx opal open opera optic oracle
    orange orbit orchard orchid order organ oriole osprey otter outback outdoor outpost oval oven
    overcoat overture owl owner oyster pace paddle padlock page pagoda pail paint paisley palace palette
    palm pancake panda panel panther pantry papaya paper paprika parade parasol parcel park parrot
    parsley parsnip party pass pasta paste pastel pastry patch path patio patrol pause peach peacock
    peak peanut peapod pear pearl pebble pecan pedal pelican pen pencil pendant penguin penknife people
    pepper perch perfect permit pet petal pewter pheasant phoenix piano piccolo picnic picture pie pier
    pig pigeon pillow pilot pinafore pine pinecone pink pinwheel pioneer pipe pirate pitch pixel pizza
    place plain planet plank plant plate plateau platinum plaza plenty plover plum plumber plume pocket
    poem poet polar pole polish poncho pond pony pool popcorn poppy porch porridge port post postcard
    postman potato pothole pottery powder power prairie pretzel primrose prince print prism prize proud
    pudding puddle puffin pullover pulse pumpkin pupil puppy purple puzzle pyramid quail quarry quarter
    quartz queen quest quick quiet quilt quiz quokka quote rabbit raccoon radar radio radish raft rafter
    ragtime rail railway rain rainbow rainfall raisin rake rambler ranch range rapid rascal rattle raven
    ravine razor reading ready realm recipe record recorder red redwood reef regal reindeer relay relic
    remedy remote rescue rhythm ribbon rice rich riddle ride ridge ring ripple river road roadside
    roadway robin robot rock rocket rockpool rodeo roof rooftop room rooster root rope rose rosebud
    rosemary rotor round route rowboat rowing royal rubber ruby ruffle rug ruler rumble runway rural
    rust rustic saddle safari safe saffron saga sage sail sailor salad salmon salon salsa salt sample
    sand sandal sandbar sapphire sardine satchel satin sauce saucer sausage savanna sawmill scale
    scallop scarf scarlet scene scholar school science scoop scooter scout screen script sculptor sea
    seagull seahorse seal seashell seaside season seat second secret seed sequoia serene sesame seven
    shade shadow shallow shamrock shape share shark sheep shelf shell shelter sherbet shield shimmer
    ship shipyard shirt shoe shore short shoulder shovel shrimp shrub side sierra signal signpost silent
    silk silver simple singer siren sister six sketch ski skill skin skirt sky skylark skyline slate
    sled sledge sleep slice slipper slope small smile smoke smooth snack snail snake snow snowball
    snowdrop soap soccer sock sofa soft soil solar soldier solid solstice song songbird sonic sonnet
    sorbet soup south space spaniel spark sparkle sparrow spice spider spike spinach spindle spinning
    spirit splash spoon sport spot spray spring sprout spruce square squash squid squirrel stable
    stadium staff stage stairs stamp star starfish starling station statue steady steam steel stellar
    stem step stepping sterling stew stick still stockpot stone stool stork storm story stove straw
    stream street string stripe strong strudel student studio sugar suit summer summit sun sunbeam
    sunday sundial sunrise sunset sunshade supper surf swallow swan sweater sweet swift swing switch
    sword sycamore symbol syrup table tablet tadpole taffy tail talent tamarind tango tank tape tapestry
    target tartan taxi tea teacher teacup teal team teapot teaspoon temple tempo ten tennis tent terrace
    thatch thimble thistle thread three throne thrush thunder thyme ticket tide tiger tile timber timbre
    time tin tiny tiptoe toast today toe toffee tomato tone tool toolbox tooth topaz topiary torch
    tornado total toucan tower town towpath toy track tractor trade trail train trapeze travel tray
    treasure treat tree trellis trend tribe trick tricycle trim trinket trolley trophy trout truck true
    truffle trumpet trunk trust tugboat tulip tuna tundra tunnel turkey turnip turtle tutor tuxedo
    twelve twenty twig twilight twin two ukulele umber umbrella uncle unicorn union unique unit universe
    upland upper upstairs urban useful vagabond valiant valley value valve van vanguard vanilla vapour
    vase vault velour velvet venus veranda verse vessel vest vet video view viking villa village vine
    vineyard vinyl viola violet violin visit vista vivid voice volcano vortex vote voyage wafer waffle
    wagon waist walk walkway wall walnut walrus wander warbler wardrobe warm wash wasp watch water wave
    wax wealth weasel weather web wedding week weekend well west wetland whale wheat wheel whisper
    whistle white wide wigwam wild wildcat willow wind windmill window wine wing winter wire wise
    wishbone wizard wolf wombat wonder wood woodland wool word work workshop world worm wrangler wren
    wrist writer yacht yard yarn year yellow yodel yoga yogurt yonder young youth zebra zephyr zero zest
    zigzag zinc zipper zodiac zone zoo
""".split()
)

assert len(WORDS) == 2048 and len(set(WORDS)) == 2048
