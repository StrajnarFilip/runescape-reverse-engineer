/* Minimap projection, foreground input guards and prayer key chords. */
#include "fixture.h"

#include <math.h>

#include "input.h"
#include "inventory.h"
#include "process.h"

#define KEY_CHORD_FRESHNESS_NS 150000000ull
#define FIXTURE_ABILITY_ID     103u
#define FIXTURE_ITEM_TOKEN     99ull

static void projects_minimap_tiles_and_guards_actions(void)
{
    rs3_position player_tile = {1, 3200, 3200, 0};
    rs3_minimap minimap = {.anchor = player_tile,
                           .screen_x = -250,
                           .screen_y = 400,
                           .east_dx = 3,
                           .east_dy = 4,
                           .north_dx = 4,
                           .north_dy = -3,
                           .radius_pixels = 25};
    POINT pixel;
    assert(rs3_sizeof(RS3_SIZE_MINIMAP) == sizeof minimap);
    assert(input_project_minimap_tile(&player_tile, &minimap, 3203, 3204, 0, &pixel) == RS3_OK);
    assert(pixel.x == -225 && pixel.y == 400);
    assert(input_project_minimap_tile(&player_tile, &minimap, 3199, 3198, 0, &pixel) == RS3_OK);
    assert(pixel.x == -261 && pixel.y == 402);
    assert(input_project_minimap_tile(&player_tile, &minimap, 3203, 3205, 0, &pixel) ==
           RS3_E_TARGET);
    assert(input_project_minimap_tile(&player_tile, &minimap, 3203, 3204, 1, &pixel) ==
           RS3_E_TARGET);
    assert(input_project_minimap_tile(&player_tile, &minimap, -1, 3200, 0, &pixel) ==
           RS3_E_ARGUMENT);

    /* The calibration must describe the sampled tile. */
    player_tile.x++;
    assert(input_project_minimap_tile(&player_tile, &minimap, 3203, 3204, 0, &pixel) ==
           RS3_E_STATE);
    player_tile.x--;

    /* Non-finite or degenerate axes are rejected. */
    minimap.north_dx = NAN;
    assert(input_project_minimap_tile(&player_tile, &minimap, 3203, 3204, 0, &pixel) ==
           RS3_E_ARGUMENT);
    minimap.north_dx = -2.25;
    assert(input_project_minimap_tile(&player_tile, &minimap, 3203, 3204, 0, &pixel) ==
           RS3_E_ARGUMENT);
    minimap.north_dx = 4;

    /* A fresh fixture without a verified frame fails before dispatch. */
    fixture *test_fixture = fixture_create_empty();
    rs3_snapshot *snapshot = test_fixture->snapshot;
    assert(rs3_move_to_tile(snapshot, 3200, 3200, 0, &minimap) == RS3_E_STATE);
    assert(rs3_interact(snapshot, 1, 0, 0, 0) == RS3_E_ARGUMENT);
    assert(rs3_activate_ability(snapshot, 1, VK_LWIN) == RS3_E_ARGUMENT);

    /* With a verified frame, missing abilities, NPCs and off-map tiles are targets. */
    snapshot->profile = &profile_compatibility;
    snapshot->position = player_tile;
    snapshot->info.status = RS3_AVAILABLE;
    snapshot->info.pid = GetCurrentProcessId();
    snapshot->info.process_creation_time = process_creation_time(GetCurrentProcess());
    snapshot->info.monotonic_ns = rs3_monotonic_ns();
    assert(rs3_activate_ability(snapshot, 1, 'Q') == RS3_E_TARGET);
    assert(rs3_interact(snapshot, 1, RS3_ENTITY_OPEN_MENU, 0, 0) == RS3_E_TARGET);
    assert(rs3_move_to_tile(snapshot, 3210, 3200, 0, &minimap) == RS3_E_TARGET);

    /* A frame from the future, as after a clock mismatch, is stale. */
    snapshot->info.monotonic_ns += 5000000000ull;
    assert(rs3_interact(snapshot, 0, RS3_ENTITY_SELECT_OPTION, 0, 0) == RS3_E_STATE);
    fixture_destroy(test_fixture);
}

static void builds_chords_and_releases_partial_insertions(void)
{
    INPUT chord[MAX_CHORD_INPUTS];
    INPUT releases[MAX_CHORD_INPUTS];
    uint32_t chord_length;
    assert(input_build_key_chord(VK_F1, RS3_KEY_CTRL, chord, &chord_length) == RS3_OK);
    assert(chord_length == 4);
    assert(chord[0].ki.wVk == VK_CONTROL && chord[0].ki.dwFlags == 0);
    assert(chord[1].ki.wVk == VK_F1 && chord[1].ki.dwFlags == 0);
    assert(chord[2].ki.wVk == VK_F1 && chord[2].ki.dwFlags == KEYEVENTF_KEYUP);
    assert(chord[3].ki.wVk == VK_CONTROL && chord[3].ki.dwFlags == KEYEVENTF_KEYUP);

    /* Only the keys pressed by the inserted prefix are released, newest first. */
    for (uint32_t inserted = 1; inserted < 4; inserted++)
    {
        uint32_t release_count = input_release_inserted(chord, inserted, releases);
        assert(release_count == (inserted == 2 ? 2u : 1u));
        for (uint32_t index = 0; index < release_count; index++)
        {
            assert(releases[index].ki.dwFlags & KEYEVENTF_KEYUP);
        }
        assert(releases[release_count - 1].ki.wVk == VK_CONTROL);
    }

    uint32_t all_modifiers = RS3_KEY_CTRL | RS3_KEY_SHIFT | RS3_KEY_ALT;
    assert(input_build_key_chord('A', all_modifiers, chord, &chord_length) == RS3_OK);
    assert(chord_length == MAX_CHORD_INPUTS);
    assert(input_build_key_chord(VK_CONTROL, 0, chord, &chord_length) == RS3_E_ARGUMENT);

    fixture *test_fixture = fixture_create_empty();
    assert(rs3_set_prayer(test_fixture->snapshot, RS3_PRAYER_MAGIC, VK_F1, RS3_KEY_CTRL) ==
           RS3_E_STATE);
    assert(rs3_set_prayer(test_fixture->snapshot, RS3_PRAYER_MAGIC, VK_F1, 8) == RS3_E_ARGUMENT);
    fixture_destroy(test_fixture);
}

static void rejects_invalid_or_ill_conditioned_minimap_calibration(void)
{
    rs3_position origin = {1, 3200, 3200, 0};
    rs3_minimap minimap = {.anchor = origin,
                           .screen_x = 100,
                           .screen_y = 100,
                           .east_dx = 4,
                           .north_dy = -4,
                           .radius_pixels = 30};
    POINT point = {123, 456};
    assert(input_project_minimap_tile(NULL, &minimap, 3201, 3200, 0, &point) == RS3_E_ARGUMENT);
    assert(input_project_minimap_tile(&origin, NULL, 3201, 3200, 0, &point) == RS3_E_ARGUMENT);
    assert(input_project_minimap_tile(&origin, &minimap, 3201, 3200, 0, NULL) == RS3_E_ARGUMENT);
    minimap.north_dx = 4;
    minimap.north_dy = 1e-10;
    assert(input_project_minimap_tile(&origin, &minimap, 3201, 3200, 0, &point) == RS3_E_ARGUMENT);
    assert(point.x == 123 && point.y == 456);
    minimap.north_dx = 0;
    minimap.north_dy = -4;
    origin.valid = 2;
    assert(input_project_minimap_tile(&origin, &minimap, 3201, 3200, 0, &point) == RS3_E_STATE);
}

/** Prepare only; no positive-path test calls a foreground-input entry point. */
static fixture *key_chord_fixture(void)
{
    fixture *test_fixture = fixture_create_empty();
    rs3_snapshot *snapshot = test_fixture->snapshot;
    snapshot->profile = &profile_primary;
    snapshot->info.status = RS3_AVAILABLE;
    snapshot->info.pid = FIXTURE_PID;
    snapshot->info.process_creation_time = FIXTURE_PROCESS_CREATION_TIME;
    snapshot->info.monotonic_ns = rs3_monotonic_ns();
    snapshot->combat.scene_epoch = 1;
    snapshot->combat.scene_state = LAYOUT_IN_GAME_STATE;
    snapshot->inventory_info.ability_count = 1;
    snapshot->abilities[0].struct_id = FIXTURE_ABILITY_ID;
    snapshot->inventory_info.flags = RS3_INVENTORY_BACKPACK_READ;
    snapshot->inventory_info.backpack_count = BACKPACK_SLOT_COUNT;
    snapshot->items[0] = (rs3_item){.container_id = RS3_CONTAINER_BACKPACK,
                                    .slot = 0,
                                    .item_id = FIXTURE_ITEM_BREW_6,
                                    .quantity = 1,
                                    .token = FIXTURE_ITEM_TOKEN};
    return test_fixture;
}

static void prepares_modified_abilities_and_rejects_missing_or_ambiguous_ids(void)
{
    fixture *test_fixture = key_chord_fixture();
    INPUT chord[MAX_CHORD_INPUTS];
    uint32_t count = 0;
    rs3_snapshot *snapshot = test_fixture->snapshot;
    assert(input_prepare_ability_chord(snapshot, FIXTURE_ABILITY_ID, 'G', RS3_KEY_ALT, chord,
                                       &count) == RS3_OK);
    assert(count == 4 && chord[0].ki.wVk == VK_MENU && chord[1].ki.wVk == 'G');
    assert(input_prepare_ability_chord(snapshot, FIXTURE_ABILITY_ID + 1, 'G', 0, chord, &count) ==
           RS3_E_TARGET);
    snapshot->inventory_info.ability_count = 2;
    snapshot->abilities[1].struct_id = FIXTURE_ABILITY_ID;
    assert(input_prepare_ability_chord(snapshot, FIXTURE_ABILITY_ID, 'G', 0, chord, &count) ==
           RS3_E_TARGET);
    snapshot->inventory_info.ability_count = RS3_MAX_ABILITIES + 1;
    assert(input_prepare_ability_chord(snapshot, FIXTURE_ABILITY_ID, 'G', 0, chord, &count) ==
           RS3_E_STATE);
    assert(rs3_activate_ability_chord(NULL, FIXTURE_ABILITY_ID, 'G', 0) == RS3_E_ARGUMENT);
    fixture_destroy(test_fixture);
}

static void item_chord_requires_exact_slot_dose_token_and_quantity(void)
{
    fixture *test_fixture = key_chord_fixture();
    INPUT chord[MAX_CHORD_INPUTS];
    uint32_t count = 0;
    rs3_snapshot *snapshot = test_fixture->snapshot;
    assert(input_prepare_item_chord(snapshot, 0, FIXTURE_ITEM_BREW_6, FIXTURE_ITEM_TOKEN, VK_F5,
                                    RS3_KEY_CTRL | RS3_KEY_SHIFT, chord, &count) == RS3_OK);
    assert(count == 6 && chord[0].ki.wVk == VK_CONTROL && chord[1].ki.wVk == VK_SHIFT);
    snapshot->items[0].item_id = FIXTURE_ITEM_BREW_5;
    assert(input_prepare_item_chord(snapshot, 0, FIXTURE_ITEM_BREW_6, FIXTURE_ITEM_TOKEN, VK_F5, 0,
                                    chord, &count) == RS3_E_TARGET);
    snapshot->items[0].item_id = FIXTURE_ITEM_BREW_6;
    snapshot->items[0].slot = 1;
    assert(input_prepare_item_chord(snapshot, 0, FIXTURE_ITEM_BREW_6, FIXTURE_ITEM_TOKEN, VK_F5, 0,
                                    chord, &count) == RS3_E_TARGET);
    snapshot->items[0].slot = 0;
    snapshot->items[0].token++;
    assert(input_prepare_item_chord(snapshot, 0, FIXTURE_ITEM_BREW_6, FIXTURE_ITEM_TOKEN, VK_F5, 0,
                                    chord, &count) == RS3_E_TARGET);
    snapshot->items[0].token = FIXTURE_ITEM_TOKEN;
    snapshot->items[0].quantity = 0;
    assert(input_prepare_item_chord(snapshot, 0, FIXTURE_ITEM_BREW_6, FIXTURE_ITEM_TOKEN, VK_F5, 0,
                                    chord, &count) == RS3_E_TARGET);
    snapshot->items[0].quantity = 1;
    snapshot->items[0].flags = RS3_ITEM_AMBIGUOUS_IDENTITY;
    assert(input_prepare_item_chord(snapshot, 0, FIXTURE_ITEM_BREW_6, FIXTURE_ITEM_TOKEN, VK_F5, 0,
                                    chord, &count) == RS3_E_TARGET);
    fixture_destroy(test_fixture);
}

static void key_chords_reject_stale_scene_clock_and_unknown_inventory(void)
{
    fixture *test_fixture = key_chord_fixture();
    INPUT chord[MAX_CHORD_INPUTS];
    uint32_t count;
    rs3_snapshot *snapshot = test_fixture->snapshot;
    snapshot->info.monotonic_ns = rs3_monotonic_ns() - KEY_CHORD_FRESHNESS_NS - 1;
    assert(input_prepare_ability_chord(snapshot, FIXTURE_ABILITY_ID, VK_F5, 0, chord, &count) ==
           RS3_E_STATE);
    snapshot->info.monotonic_ns = rs3_monotonic_ns() + KEY_CHORD_FRESHNESS_NS;
    assert(input_prepare_ability_chord(snapshot, FIXTURE_ABILITY_ID, VK_F5, 0, chord, &count) ==
           RS3_E_STATE);
    snapshot->info.monotonic_ns = rs3_monotonic_ns();
    snapshot->player.clock_stalled_ns = KEY_CHORD_FRESHNESS_NS + 1;
    assert(input_prepare_ability_chord(snapshot, FIXTURE_ABILITY_ID, VK_F5, 0, chord, &count) ==
           RS3_E_STATE);
    snapshot->player.clock_stalled_ns = 0;
    snapshot->combat.scene_epoch = 0;
    assert(input_prepare_ability_chord(snapshot, FIXTURE_ABILITY_ID, VK_F5, 0, chord, &count) ==
           RS3_E_STATE);
    snapshot->combat.scene_epoch = 1;
    snapshot->combat.scene_state = 0;
    assert(input_prepare_ability_chord(snapshot, FIXTURE_ABILITY_ID, VK_F5, 0, chord, &count) ==
           RS3_E_STATE);
    snapshot->combat.scene_state = LAYOUT_IN_GAME_STATE;
    snapshot->inventory_info.flags = 0;
    assert(input_prepare_item_chord(snapshot, 0, FIXTURE_ITEM_BREW_6, FIXTURE_ITEM_TOKEN, VK_F5, 0,
                                    chord, &count) == RS3_E_STATE);
    snapshot->inventory_info.flags = RS3_INVENTORY_BACKPACK_READ;
    snapshot->inventory_info.backpack_count = 0;
    assert(input_prepare_item_chord(snapshot, 0, FIXTURE_ITEM_BREW_6, FIXTURE_ITEM_TOKEN, VK_F5, 0,
                                    chord, &count) == RS3_E_STATE);
    assert(rs3_activate_item_chord(snapshot, BACKPACK_SLOT_COUNT, FIXTURE_ITEM_BREW_6,
                                   FIXTURE_ITEM_TOKEN, VK_F5, 0) == RS3_E_ARGUMENT);
    assert(rs3_activate_item_chord(snapshot, 0, FIXTURE_ITEM_BREW_6, 0, VK_F5, 0) ==
           RS3_E_ARGUMENT);
    fixture_destroy(test_fixture);
}

static void copied_policy_snapshot_survives_source_changes_and_destruction(void)
{
    fixture *test_fixture = key_chord_fixture();
    rs3_snapshot *source = test_fixture->snapshot;
    source->info.sequence = 77;
    source->spatial.player.target_kind = RS3_SPATIAL_TARGET_NPC;
    source->spatial.player.target_runtime_id = FIXTURE_NPC_RUNTIME_ID;
    rs3_snapshot *copy = NULL;
    assert(rs3_snapshot_create(&copy) == RS3_OK);
    assert(rs3_snapshot_copy(NULL, copy) == RS3_E_ARGUMENT);
    assert(rs3_snapshot_copy(source, NULL) == RS3_E_ARGUMENT);
    assert(rs3_snapshot_copy(source, copy) == RS3_OK);
    assert(rs3_snapshot_copy(copy, copy) == RS3_OK);
    assert(copy->info.sequence == 77);
    assert(copy->info.monotonic_ns == source->info.monotonic_ns);
    assert(copy->info.process_creation_time == source->info.process_creation_time);
    assert(copy->spatial.player.target_runtime_id == FIXTURE_NPC_RUNTIME_ID);
    source->info.sequence++;
    source->items[0].item_id = FIXTURE_ITEM_BREW_5;
    source->items[0].token++;
    source->spatial.player.target_runtime_id++;
    INPUT chord[MAX_CHORD_INPUTS];
    uint32_t count;
    assert(input_prepare_item_chord(source, 0, FIXTURE_ITEM_BREW_6, FIXTURE_ITEM_TOKEN, VK_F5, 0,
                                    chord, &count) == RS3_E_TARGET);
    assert(input_prepare_item_chord(copy, 0, FIXTURE_ITEM_BREW_6, FIXTURE_ITEM_TOKEN, VK_F5, 0,
                                    chord, &count) == RS3_OK);
    fixture_destroy(test_fixture);
    /* A copied snapshot owns the arrays; it never borrows the source's lifetime. */
    assert(copy->info.sequence == 77);
    assert(copy->items[0].item_id == FIXTURE_ITEM_BREW_6);
    assert(copy->items[0].token == FIXTURE_ITEM_TOKEN);
    assert(copy->spatial.player.target_runtime_id == FIXTURE_NPC_RUNTIME_ID);
    assert(input_prepare_ability_chord(copy, FIXTURE_ABILITY_ID, VK_F5, RS3_KEY_CTRL, chord,
                                       &count) == RS3_OK);
    rs3_snapshot_destroy(copy);
}

static void navigation_and_oem_bindings_preserve_extended_key_flags(void)
{
    INPUT events[MAX_CHORD_INPUTS], releases[MAX_CHORD_INPUTS];
    uint32_t count = 0;
    const uint32_t navigation_keys[] = {VK_PRIOR, VK_NEXT, VK_INSERT, VK_HOME, VK_DELETE};
    for (unsigned index = 0; index < sizeof navigation_keys / sizeof *navigation_keys; index++)
    {
        uint32_t key = navigation_keys[index];
        assert(input_build_key_chord(key, RS3_KEY_CTRL, events, &count) == RS3_OK);
        assert(count == 4);
        assert(events[1].ki.wVk == key);
        assert(events[1].ki.dwFlags == KEYEVENTF_EXTENDEDKEY);
        assert(events[2].ki.dwFlags == (KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP));
        assert(input_release_inserted(events, 2, releases) == 2);
        assert(releases[0].ki.wVk == key);
        assert(releases[0].ki.dwFlags == (KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP));
    }
    assert(input_build_key_chord(VK_OEM_PLUS, 0, events, &count) == RS3_OK);
    assert(count == 2 && events[0].ki.dwFlags == 0);
    assert(input_build_key_chord(VK_LEFT, 0, events, &count) == RS3_E_ARGUMENT);
}

static void ability_item_batch_prepares_both_and_preserves_order(void)
{
    fixture *test_fixture = key_chord_fixture();
    INPUT events[MAX_CHORD_BATCH_INPUTS], releases[MAX_CHORD_INPUTS];
    uint32_t count = 0;
    assert(input_prepare_ability_item_batch(test_fixture->snapshot, FIXTURE_ABILITY_ID, 'F', 0, 0,
                                            FIXTURE_ITEM_BREW_6, FIXTURE_ITEM_TOKEN, VK_NEXT, 0,
                                            events, &count) == RS3_OK);
    assert(count == 4);
    assert(events[0].ki.wVk == 'F' && events[0].ki.dwFlags == 0);
    assert(events[1].ki.wVk == 'F' && events[1].ki.dwFlags == KEYEVENTF_KEYUP);
    assert(events[2].ki.wVk == VK_NEXT && events[2].ki.dwFlags == KEYEVENTF_EXTENDEDKEY);
    assert(events[3].ki.wVk == VK_NEXT &&
           events[3].ki.dwFlags == (KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP));
    uint32_t modifiers = RS3_KEY_CTRL | RS3_KEY_SHIFT | RS3_KEY_ALT;
    assert(input_prepare_ability_item_batch(test_fixture->snapshot, FIXTURE_ABILITY_ID, 'F',
                                            modifiers, 0, FIXTURE_ITEM_BREW_6, FIXTURE_ITEM_TOKEN,
                                            VK_NEXT, modifiers, events, &count) == RS3_OK);
    assert(count == MAX_CHORD_BATCH_INPUTS);
    /* Every possible partial insertion can release all keys owned by both chords. */
    for (uint32_t inserted = 1; inserted < count; inserted++)
    {
        uint32_t releases_count = input_release_inserted(events, inserted, releases);
        assert(releases_count <= MAX_CHORD_INPUTS);
        for (uint32_t index = 0; index < releases_count; index++)
        {
            assert(releases[index].ki.dwFlags & KEYEVENTF_KEYUP);
        }
    }
    fixture_destroy(test_fixture);
}

static void invalid_second_action_never_exposes_a_partial_batch(void)
{
    fixture *test_fixture = key_chord_fixture();
    INPUT events[MAX_CHORD_BATCH_INPUTS] = {0};
    uint32_t count = 999;
    assert(input_prepare_ability_item_batch(test_fixture->snapshot, FIXTURE_ABILITY_ID, 'F', 0, 0,
                                            FIXTURE_ITEM_BREW_5, FIXTURE_ITEM_TOKEN, VK_NEXT, 0,
                                            events, &count) == RS3_E_TARGET);
    assert(count == 0 && events[0].type == 0);
    assert(input_prepare_ability_item_batch(test_fixture->snapshot, FIXTURE_ABILITY_ID, 'F', 0, 0,
                                            FIXTURE_ITEM_BREW_6, FIXTURE_ITEM_TOKEN, VK_LWIN, 0,
                                            events, &count) == RS3_E_ARGUMENT);
    assert(count == 0 && events[0].type == 0);
    fixture_destroy(test_fixture);
}

static void target_item_ability_batch_checks_identity_and_keeps_a_s_g_order(void)
{
    fixture *test_fixture = key_chord_fixture();
    rs3_snapshot *snapshot = test_fixture->snapshot;
    snapshot->info.npc_count = 1;
    snapshot->npcs[0] = (rs3_npc){.instance_id = 123, .config_id = 22891, .flags = RS3_NPC_CONFIG};
    rs3_key_action actions[3] = {
        {.kind = RS3_KEY_ACTION_TARGET_CYCLE,
         .virtual_key = 'A',
         .expected_instance_id = 123,
         .expected_config_id = 22891},
        {.kind = RS3_KEY_ACTION_ITEM,
         .virtual_key = 'S',
         .slot = 0,
         .expected_item_id = FIXTURE_ITEM_BREW_6,
         .expected_token = FIXTURE_ITEM_TOKEN},
        {.kind = RS3_KEY_ACTION_ABILITY, .virtual_key = 'G', .ability_id = FIXTURE_ABILITY_ID}};
    INPUT events[MAX_TARGET_BATCH_INPUTS] = {0};
    uint32_t count = 0;
    assert(rs3_key_action_sizeof() == 48);
    assert(input_prepare_key_batch(snapshot, actions, sizeof *actions, 3, events, &count) ==
           RS3_OK);
    assert(count == 6);
    assert(events[0].ki.wVk == 'A' && events[2].ki.wVk == 'S' && events[4].ki.wVk == 'G');
    for (uint32_t index = 0; index < count; index++)
    {
        assert(events[index].ki.dwFlags == (index % 2 ? KEYEVENTF_KEYUP : 0));
    }
    actions[2].ability_id++;
    assert(input_prepare_key_batch(snapshot, actions, sizeof *actions, 3, events, &count) ==
           RS3_E_TARGET);
    assert(count == 0);
    actions[2].ability_id--;
    snapshot->npcs[0].instance_id++;
    assert(input_prepare_key_batch(snapshot, actions, sizeof *actions, 3, events, &count) ==
           RS3_E_TARGET);
    assert(count == 0);
    assert(input_prepare_key_batch(snapshot, actions, sizeof *actions - 1, 3, events, &count) ==
           RS3_E_ABI);
    assert(input_prepare_key_batch(snapshot, actions, sizeof *actions, 4, events, &count) ==
           RS3_E_ARGUMENT);
    fixture_destroy(test_fixture);
}

static void three_chord_partial_cleanup_leaves_no_owned_keys_down(void)
{
    fixture *test_fixture = key_chord_fixture();
    rs3_key_action actions[3];
    for (uint32_t index = 0; index < 3; index++)
    {
        actions[index] = (rs3_key_action){.kind = RS3_KEY_ACTION_ABILITY,
                                          .ability_id = FIXTURE_ABILITY_ID,
                                          .virtual_key = 'A' + index,
                                          .modifiers = RS3_KEY_CTRL | RS3_KEY_SHIFT | RS3_KEY_ALT};
    }
    INPUT events[MAX_TARGET_BATCH_INPUTS], releases[MAX_CHORD_INPUTS];
    uint32_t count = 0;
    assert(input_prepare_key_batch(test_fixture->snapshot, actions, sizeof *actions, 3, events,
                                   &count) == RS3_OK);
    assert(count == MAX_TARGET_BATCH_INPUTS);
    for (uint32_t prefix = 1; prefix < count; prefix++)
    {
        unsigned char held[256] = {0};
        for (uint32_t index = 0; index < prefix; index++)
        {
            held[events[index].ki.wVk] = !(events[index].ki.dwFlags & KEYEVENTF_KEYUP);
        }
        uint32_t release_count = input_release_inserted(events, prefix, releases);
        for (uint32_t index = 0; index < release_count; index++)
        {
            assert(held[releases[index].ki.wVk]);
            held[releases[index].ki.wVk] = 0;
        }
        for (uint32_t key = 0; key < 256; key++)
        {
            assert(!held[key]);
        }
    }
    fixture_destroy(test_fixture);
}

int main(void)
{
    RUN_TEST(projects_minimap_tiles_and_guards_actions);
    RUN_TEST(builds_chords_and_releases_partial_insertions);
    RUN_TEST(rejects_invalid_or_ill_conditioned_minimap_calibration);
    RUN_TEST(prepares_modified_abilities_and_rejects_missing_or_ambiguous_ids);
    RUN_TEST(item_chord_requires_exact_slot_dose_token_and_quantity);
    RUN_TEST(key_chords_reject_stale_scene_clock_and_unknown_inventory);
    RUN_TEST(copied_policy_snapshot_survives_source_changes_and_destruction);
    RUN_TEST(navigation_and_oem_bindings_preserve_extended_key_flags);
    RUN_TEST(ability_item_batch_prepares_both_and_preserves_order);
    RUN_TEST(invalid_second_action_never_exposes_a_partial_batch);
    RUN_TEST(target_item_ability_batch_checks_identity_and_keeps_a_s_g_order);
    RUN_TEST(three_chord_partial_cleanup_leaves_no_owned_keys_down);
    puts("PASS: input tests");
    return 0;
}
