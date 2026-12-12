# Wardrobe movement references

## Native motion candidate (1.1.0)

The new loops are nine-frame animated adaptations of Quant's Iskra artwork,
not one-to-one copies of the eight-column reference tracks below. The
importer removes the dark preview matte and places the drawings on the
320 px transparent canvas. The V3 manifest keeps `frame_ms` for compatibility;
`durations_ms` supplies one duration per drawing for nine-frame scenes.
Eight-frame scenes retain their constant interval. The desktop plays the
two independent sit/rise sequences once. The widget only stages standing
status loops, not placement transitions.

Two Classic corner loops are offline repairs from their own takes, never
mirrored: the upper-right toe caps are composited from intact exposures of the
same performance with a feathered join, and the lower-right floor-resting arm is
replaced by the wall-braced arm of the same look's right-wall idle, anchored at
the shoulder. The Studio sit/rise sequences rescale per frame between the two
idle junctions with a smoothstep interpolation, recentered around the feet.

## Earlier movement studies

Classic and Studio use eight-column reference strips decoded from actual recordings. Each column specifies the original zero-based presentation-order frame and timestamp (seconds). Where two tracks are specified, the first establishes body support and the second informs the gesture. This is video-guided full-figure drawing, not automatic motion capture. A hand close-up does not supply leg motion. Expressions, costume dynamics, interactions with props and the return to the loop boundary are staged for Iskra. The Workshop set is retained as the comparison baseline and does not claim this per-column mapping.

The following records describe the generation inputs, not measured joint coordinates of the finished drawings. No source images, video or performers’ likenesses are included. See the [Pexels license](https://www.pexels.com/license/) for the credited source recordings.

## Reference tracks

The earlier eight-frame V3 release holds each drawing for roughly one third longer than the
motion study: multiply each original duration by 4/3, then round once to
the nearest 10 ms. This applies to loops and the individual beats of each
native transition. For example, standing idle is 230 ms per drawing
(1.84 s per cycle); typing is 160 ms (1.28 s). The source video timestamps
below identify the poses, not their playback delays. The plugin reads the
same loop timings as the companion. Legacy packs keep their own tempo.

| Role | Recording | Source frame numbers (columns 1–8) | Presentation times (s) |
|---|---|---|---|
| anger | [5698831](https://www.pexels.com/video/woman-claiming-and-frustrated-5698831/) | 14, 22, 30, 43, 58, 76, 94, 105 | 0.584, 0.918, 1.251, 1.793, 2.419, 3.170, 3.921, 4.379 |
| blush | [7688644](https://www.pexels.com/video/a-woman-flipping-her-hair-while-sitting-on-a-floor-7688644/) | 12, 23, 35, 48, 59, 73, 91, 111 | 0.480, 0.920, 1.400, 1.920, 2.360, 2.920, 3.640, 4.440 |
| dance_back | [9465413](https://www.pexels.com/video/a-woman-dancing-in-the-room-9465413/) | 12, 25, 35, 50, 61, 75, 90, 110 | 0.480, 1.000, 1.400, 2.000, 2.440, 3.000, 3.600, 4.400 |
| floor | [6547995](https://www.pexels.com/video/a-woman-in-activewear-sitting-on-the-floor-6547995/) | 34, 43, 55, 70, 84, 94, 79, 53 | 1.418, 1.793, 2.294, 2.920, 3.503, 3.921, 3.295, 2.211 |
| floor_dance | [9465545](https://www.pexels.com/video/back-view-of-a-woman-dancing-while-sitting-on-the-floor-9465545/) | 12, 25, 35, 50, 61, 75, 90, 110 | 0.480, 1.000, 1.400, 2.000, 2.440, 3.000, 3.600, 4.400 |
| focus_laptop | [5303248](https://www.pexels.com/video/a-person-typing-on-a-laptop-keyboard-5303248/) | 16, 25, 35, 44, 63, 73, 85, 93 | 0.534, 0.834, 1.168, 1.468, 2.102, 2.436, 2.836, 3.103 |
| focus_solder | [6754832](https://www.pexels.com/video/a-person-using-soldering-iron-6754832/) | 13, 22, 34, 52, 67, 84, 99, 112 | 0.520, 0.880, 1.360, 2.080, 2.680, 3.360, 3.960, 4.480 |
| hang | [5382876](https://www.pexels.com/video/a-woman-hanging-in-two-wooden-stick-5382876/) | 13, 26, 38, 50, 63, 76, 88, 100 | 0.520, 1.040, 1.520, 2.000, 2.520, 3.040, 3.520, 4.000 |
| joy | [8724467](https://www.pexels.com/video/close-up-video-of-a-happy-woman-8724467/) | 12, 23, 34, 48, 59, 73, 91, 111 | 0.480, 0.920, 1.360, 1.920, 2.360, 2.920, 3.640, 4.440 |
| question | [5698831](https://www.pexels.com/video/woman-claiming-and-frustrated-5698831/) | 23, 31, 39, 50, 59, 70, 60, 42 | 0.959, 1.293, 1.627, 2.085, 2.461, 2.920, 2.502, 1.752 |
| sadness | [4584681](https://www.pexels.com/video/a-sad-beautiful-woman-4584681/) | 12, 25, 35, 50, 61, 75, 92, 112 | 0.480, 1.000, 1.400, 2.000, 2.440, 3.000, 3.680, 4.480 |
| standing | [7325241](https://www.pexels.com/video/woman-posing-and-walking-in-studio-7325241/) | 150, 158, 165, 175, 183, 190, 183, 158 | 6.000, 6.320, 6.600, 7.000, 7.320, 7.600, 7.320, 6.320 |
| wall | [6492169](https://www.pexels.com/video/woman-leaning-and-posing-against-a-wall-6492169/) | 15, 25, 35, 47, 60, 65, 50, 30 | 0.600, 1.000, 1.400, 1.880, 2.400, 2.600, 2.000, 1.200 |

## Scene direction

| Scene | Reference tracks in order |
|---|---|
| `corner_bottom_left_idle` | floor, wall |
| `corner_bottom_right_idle` | floor, wall |
| `corner_top_left_idle` | hang |
| `corner_top_right_idle` | hang |
| `dragged` | hang |
| `floor_anger` | floor, anger |
| `floor_blush` | floor, blush |
| `floor_dance_back` | floor, floor_dance |
| `floor_focus_laptop` | floor, focus_laptop |
| `floor_focus_solder` | floor, focus_solder |
| `floor_idle` | floor |
| `floor_joy` | floor, joy |
| `floor_question` | floor, question |
| `floor_recline` | floor |
| `floor_sadness` | floor, sadness |
| `standing_anger` | standing, anger |
| `standing_blush` | standing, blush |
| `standing_dance_back` | standing, dance_back |
| `standing_focus_laptop` | standing, focus_laptop |
| `standing_focus_solder` | standing, focus_solder |
| `standing_idle` | standing |
| `standing_joy` | standing, joy |
| `standing_question` | standing, question |
| `standing_sadness` | standing, sadness |
| `top_edge_idle` | hang |
| `wall_left_anger` | wall, anger |
| `wall_left_blush` | wall, blush |
| `wall_left_dance_back` | wall, dance_back |
| `wall_left_focus_laptop` | wall, focus_laptop |
| `wall_left_focus_solder` | wall, focus_solder |
| `wall_left_idle` | wall |
| `wall_left_joy` | wall, joy |
| `wall_left_question` | wall, question |
| `wall_left_sadness` | wall, sadness |
| `wall_right_anger` | wall, anger |
| `wall_right_blush` | wall, blush |
| `wall_right_dance_back` | wall, dance_back |
| `wall_right_focus_laptop` | wall, focus_laptop |
| `wall_right_focus_solder` | wall, focus_solder |
| `wall_right_idle` | wall |
| `wall_right_joy` | wall, joy |
| `wall_right_question` | wall, question |
| `wall_right_sadness` | wall, sadness |

## Credits

The standing/floor transition studies for the new Studio and Classic drawings use
[Turkish Getup Lunge Style](https://commons.wikimedia.org/wiki/File:Turkish_Getup_Lunge_Style.webm)
by Taco Fleur / Cavemantraining ([CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)).
The study follows the order of support through the forward foot, palm and rear knee;
the weight, overhead arm and gym are not part of Iskra's action. Cropped frames
used for private reference are not included in the application.
Workshop's original floor transition instead used observations from
[Physitrack's public exercise preview](https://na.physitrack.com/home-exercise-video/getting-up-from-the-floor-variation-without-support)
(all rights reserved; no video frames distributed). Its laptop pickup and return
used [Pavel Danilyuk's laptop opening study](https://www.pexels.com/video/woman-opening-laptop-7191326/).

Reference credits for the trio, including additional Workshop observations:

- ROMAN ODINTSOV: [a-close-up-video-of-a-woman-touching-her-hair-8233001](https://www.pexels.com/video/a-close-up-video-of-a-woman-touching-her-hair-8233001/)
- Pavel Danilyuk: [a-person-typing-on-a-laptop-keyboard-5303248](https://www.pexels.com/video/a-person-typing-on-a-laptop-keyboard-5303248/)
- Tima Miroshnichenko: [a-person-using-soldering-iron-6754832](https://www.pexels.com/video/a-person-using-soldering-iron-6754832/)
- Ketut Subiyanto: [a-sad-beautiful-woman-4584681](https://www.pexels.com/video/a-sad-beautiful-woman-4584681/)
- ROCKETMANN TEAM: [a-woman-dancing-in-the-room-9465413](https://www.pexels.com/video/a-woman-dancing-in-the-room-9465413/)
- Mikhail Nilov: [a-woman-exercising-on-the-gym-floor-6739978](https://www.pexels.com/video/a-woman-exercising-on-the-gym-floor-6739978/)
- KoolShooters: [a-woman-flipping-her-hair-while-sitting-on-a-floor-7688644](https://www.pexels.com/video/a-woman-flipping-her-hair-while-sitting-on-a-floor-7688644/)
- Allan Mas: [a-woman-hanging-in-two-wooden-stick-5382876](https://www.pexels.com/video/a-woman-hanging-in-two-wooden-stick-5382876/)
- Andres Ayrton: [a-woman-in-activewear-sitting-on-the-floor-6547995](https://www.pexels.com/video/a-woman-in-activewear-sitting-on-the-floor-6547995/)
- Pavel Danilyuk: [an-upset-woman-crossing-her-arms-in-front-of-chest-8627836](https://www.pexels.com/video/an-upset-woman-crossing-her-arms-in-front-of-chest-8627836/)
- ROCKETMANN TEAM: [back-view-of-a-woman-dancing-while-sitting-on-the-floor-9465545](https://www.pexels.com/video/back-view-of-a-woman-dancing-while-sitting-on-the-floor-9465545/)
- Tima Miroshnichenko: [close-up-video-of-a-happy-woman-8724467](https://www.pexels.com/video/close-up-video-of-a-happy-woman-8724467/)
- olia danilevich: [man-doing-pull-ups-4964660](https://www.pexels.com/video/man-doing-pull-ups-4964660/)
- Kaboompics: [person-using-soldering-iron-while-repairing-circuit-board-7314033](https://www.pexels.com/video/person-using-soldering-iron-while-repairing-circuit-board-7314033/)
- Alex Green: [woman-claiming-and-frustrated-5698831](https://www.pexels.com/video/woman-claiming-and-frustrated-5698831/)
- cottonbro studio: [woman-leaning-and-posing-against-a-wall-6492169](https://www.pexels.com/video/woman-leaning-and-posing-against-a-wall-6492169/)
- KoolShooters: [woman-posing-and-walking-in-studio-7325241](https://www.pexels.com/video/woman-posing-and-walking-in-studio-7325241/)
- Miriam Alonso: [woman-sitting-on-a-yoga-mat-7590388](https://www.pexels.com/video/woman-sitting-on-a-yoga-mat-7590388/)
- Klaus Nielsen: [woman-stretching-on-the-floor-6297143](https://www.pexels.com/video/woman-stretching-on-the-floor-6297143/)
