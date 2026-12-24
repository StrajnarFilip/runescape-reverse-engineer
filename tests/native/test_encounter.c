/* P2 must distinguish raw evidence, validated semantics and unknown clocks. */
#include "fixture.h"
#include "encounter.h"

#include <math.h>
#include <string.h>

#define PACKED_VARP            6363u
#define RETALIATE_VARP         462u
#define RAW_NODE               0x880000ull
#define TICK_OWNER             0x990000ull
#define TICK_OWNER_GLOBAL_RVA  0x17345a8u
#define TICK_HANDLER_GUARD_RVA 0x36960du
#define TICK_COUNTER_OFFSET    0xdbf0u
#define STALE_TICK_AGE_NS      2000000000ull

static void auto_retaliate_requires_the_pinned_profile_and_stable_boolean(void)
{
    fixture *sample = fixture_create_for_profile(&profile_compatibility);
    sample->snapshot->info.status = RS3_AVAILABLE;
    fixture_add_block(sample, RAW_NODE, FIXTURE_VARIABLE_NODE_BYTES);
    fixture_put_variable(sample, FIXTURE_PLAYER_TABLE, RAW_NODE, RETALIATE_VARP, 0);
    const int32_t states[] = {1, 0, -1};
    int32_t observed;
    for (uint32_t raw = 0; raw < sizeof states / sizeof states[0]; raw++)
    {
        fixture_put_u64(sample, RAW_NODE + LAYOUT_VARIABLE_NODE_VALUE_OFFSET, raw);
        encounter_stage(sample->context, sample->snapshot, FIXTURE_PLAYER, FIXTURE_WORLD);
        assert(rs3_snapshot_auto_retaliate(sample->snapshot, &observed) == RS3_OK);
        assert(observed == states[raw]);
    }
    sample->context->target.profile = &profile_primary;
    fixture_put_u64(sample, RAW_NODE + LAYOUT_VARIABLE_NODE_VALUE_OFFSET, 0);
    encounter_stage(sample->context, sample->snapshot, FIXTURE_PLAYER, FIXTURE_WORLD);
    assert(rs3_snapshot_auto_retaliate(sample->snapshot, &observed) == RS3_OK && observed == -1);
    fixture_destroy(sample);
}

static void present_stage_is_not_a_phase_or_game_tick(void)
{
    fixture *test_fixture = fixture_create();
    fixture_add_block(test_fixture, RAW_NODE, FIXTURE_VARIABLE_NODE_BYTES);
    fixture_put_variable(test_fixture, FIXTURE_PLAYER_TABLE, RAW_NODE, PACKED_VARP, 3u << 21);
    encounter_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_WORLD);
    rs3_encounter_state *state = &test_fixture->snapshot->encounter;
    assert(state->stage_raw.valid && state->stage_raw.value == 3);
    assert(!state->phase.valid && state->phase.reason == RS3_ENCOUNTER_NOT_ACTIVE);
    assert(!state->enrage.valid && !state->streak.valid && !state->meter.valid &&
           !state->freedom.valid);
    assert(!state->game_tick.valid && state->game_tick.reason == RS3_ENCOUNTER_UNMAPPED);
    fixture_put_u64(test_fixture, RAW_NODE + LAYOUT_VARIABLE_NODE_VALUE_OFFSET, 5u << 21);
    encounter_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_WORLD);
    assert(state->stage_raw.valid && state->stage_raw.value == 5 && !state->phase.valid);
    fixture_destroy(test_fixture);
}

static void absence_and_zero_are_distinct(void)
{
    fixture *test_fixture = fixture_create();
    /* The basic fixture may contain Telos packed data; remove its sparse bucket. */
    uint64_t bucket = FIXTURE_PLAYER_TABLE + (PACKED_VARP % FIXTURE_BUCKET_COUNT) * 8;
    fixture_put_u64(test_fixture, bucket, FIXTURE_SENTINEL);
    encounter_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_WORLD);
    rs3_encounter_state *state = &test_fixture->snapshot->encounter;
    assert(!state->stage_raw.valid && state->stage_raw.reason == RS3_NOT_SET);
    fixture_add_block(test_fixture, RAW_NODE, FIXTURE_VARIABLE_NODE_BYTES);
    fixture_put_variable(test_fixture, FIXTURE_PLAYER_TABLE, RAW_NODE, PACKED_VARP, 0);
    encounter_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_WORLD);
    assert(state->stage_raw.valid && state->stage_raw.value == 0);
    assert(!state->phase.valid);
    fixture_destroy(test_fixture);
}

static void changed_table_invalidates_raw_fields(void)
{
    fixture *test_fixture = fixture_create();
    fixture_mutate_on_read(test_fixture, FIXTURE_PLAYER + LAYOUT_PLAYER_VARIABLE_TABLE_OFFSET, 2,
                           FIXTURE_PLAYER + LAYOUT_PLAYER_VARIABLE_TABLE_OFFSET, 0);
    encounter_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_WORLD);
    assert(!test_fixture->snapshot->encounter.stage_raw.valid);
    for (uint32_t index = 0; index < RS3_ENCOUNTER_RAW_CAPACITY; index++)
    {
        assert(!test_fixture->snapshot->encounter.raw[index].valid);
    }
    fixture_destroy(test_fixture);
}

static void snapshot_accessor_and_commit_preserve_provenance(void)
{
    fixture *test_fixture = fixture_create();
    test_fixture->snapshot->info.sequence = 7;
    test_fixture->snapshot->combat.scene_epoch = 9;
    encounter_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_WORLD);
    encounter_commit(test_fixture->context, test_fixture->snapshot);
    rs3_encounter_state state;
    assert(rs3_snapshot_encounter(test_fixture->snapshot, &state, sizeof state) == RS3_OK);
    assert(state.sample_sequence == 7 && state.scene_epoch == 9);
    assert(state.pid == FIXTURE_PID &&
           state.process_creation_time == FIXTURE_PROCESS_CREATION_TIME);
    assert(rs3_snapshot_encounter(test_fixture->snapshot, &state, 1) == RS3_E_ABI);
    assert(rs3_encounter_sizeof(RS3_ENCOUNTER_SIZE_STATE) == sizeof state);
    fixture_destroy(test_fixture);
}

static void labelled_phases_and_enrage_require_active_telos(void)
{
    fixture *test_fixture = fixture_create();
    fixture_add_block(test_fixture, RAW_NODE, FIXTURE_VARIABLE_NODE_BYTES * 2);
    fixture_put_variable(test_fixture, FIXTURE_PLAYER_TABLE, RAW_NODE, PACKED_VARP, 3u << 21);
    fixture_put_variable(test_fixture, FIXTURE_PLAYER_TABLE, RAW_NODE + FIXTURE_VARIABLE_NODE_BYTES,
                         6359, 0x7953012cu);
    rs3_snapshot *snapshot = test_fixture->snapshot;
    snapshot->info.npc_count = 1;
    snapshot->npcs[0].flags = RS3_NPC_CONFIG;
    snapshot->npcs[0].config_id = 22891;
    encounter_stage(test_fixture->context, snapshot, FIXTURE_PLAYER, FIXTURE_WORLD);
    assert(snapshot->encounter.phase.valid && snapshot->encounter.phase.value == 4);
    assert(snapshot->encounter.enrage.valid && snapshot->encounter.enrage.value == 300);
    assert(snapshot->encounter.enrage.source_varp == 6359);
    const uint32_t captured_stages[] = {0, 1, 2, 3};
    const int64_t expected_phases[] = {1, 2, 3, 4};
    for (unsigned index = 0; index < 4; index++)
    {
        fixture_put_u64(test_fixture, RAW_NODE + LAYOUT_VARIABLE_NODE_VALUE_OFFSET,
                        captured_stages[index] << 21);
        encounter_stage(test_fixture->context, snapshot, FIXTURE_PLAYER, FIXTURE_WORLD);
        assert(snapshot->encounter.phase.valid &&
               snapshot->encounter.phase.value == expected_phases[index]);
    }
    fixture_put_u64(test_fixture,
                    RAW_NODE + FIXTURE_VARIABLE_NODE_BYTES + LAYOUT_VARIABLE_NODE_VALUE_OFFSET,
                    0x795301f4u);
    encounter_stage(test_fixture->context, snapshot, FIXTURE_PLAYER, FIXTURE_WORLD);
    assert(snapshot->encounter.enrage.valid && snapshot->encounter.enrage.value == 500);
    fixture_put_u64(test_fixture, RAW_NODE + LAYOUT_VARIABLE_NODE_VALUE_OFFSET, 4u << 21);
    encounter_stage(test_fixture->context, snapshot, FIXTURE_PLAYER, FIXTURE_WORLD);
    assert(!snapshot->encounter.phase.valid &&
           snapshot->encounter.phase.reason == RS3_ENCOUNTER_UNMAPPED);
    snapshot->npcs[0].config_id = 22892;
    encounter_stage(test_fixture->context, snapshot, FIXTURE_PLAYER, FIXTURE_WORLD);
    assert(!snapshot->encounter.phase.valid && !snapshot->encounter.enrage.valid);
    snapshot->npcs[0].config_id = 22891;
    fixture_put_u64(test_fixture,
                    RAW_NODE + FIXTURE_VARIABLE_NODE_BYTES + LAYOUT_VARIABLE_NODE_VALUE_OFFSET,
                    0x595301f4u);
    encounter_stage(test_fixture->context, snapshot, FIXTURE_PLAYER, FIXTURE_WORLD);
    assert(!snapshot->encounter.phase.valid && !snapshot->encounter.enrage.valid);
    fixture_put_u64(test_fixture,
                    RAW_NODE + FIXTURE_VARIABLE_NODE_BYTES + LAYOUT_VARIABLE_NODE_VALUE_OFFSET,
                    0x795301f4u);
    test_fixture->context->target.profile = &profile_compatibility;
    encounter_stage(test_fixture->context, snapshot, FIXTURE_PLAYER, FIXTURE_WORLD);
    /* Compatibility Mode publishes the enrage varbit (live-matched at 0-500%); phases stay
     * limited to the calibrated 0% case. */
    assert(!snapshot->encounter.phase.valid);
    assert(snapshot->encounter.enrage.valid && snapshot->encounter.enrage.value == 500);
    fixture_destroy(test_fixture);
}

static void compatibility_phase_requires_zero_enrage_and_matching_hp(void)
{
    fixture *test_fixture = fixture_create_for_profile(&profile_compatibility);
    const uint64_t enrage_node = RAW_NODE + FIXTURE_VARIABLE_NODE_BYTES;
    fixture_add_block(test_fixture, RAW_NODE, FIXTURE_VARIABLE_NODE_BYTES * 2);
    fixture_put_variable(test_fixture, FIXTURE_PLAYER_TABLE, RAW_NODE, PACKED_VARP, 2u << 21);
    fixture_put_variable(test_fixture, FIXTURE_PLAYER_TABLE, enrage_node, 6359, 0x78360000u);
    rs3_snapshot *snapshot = test_fixture->snapshot;
    snapshot->info.npc_count = 1;
    snapshot->npcs[0] = (rs3_npc){.flags = RS3_NPC_CONFIG | RS3_NPC_HEALTH,
                                  .config_id = 22891,
                                  .health_current = 200000,
                                  .health_max = 400000};
    encounter_stage(test_fixture->context, snapshot, FIXTURE_PLAYER, FIXTURE_WORLD);
    assert(snapshot->encounter.phase.valid && snapshot->encounter.phase.value == 3);
    assert(snapshot->encounter.enrage.valid && snapshot->encounter.enrage.value == 0);
    assert(!snapshot->encounter.game_tick.valid);
    snapshot->npcs[0].health_current++;
    encounter_stage(test_fixture->context, snapshot, FIXTURE_PLAYER, FIXTURE_WORLD);
    assert(!snapshot->encounter.phase.valid);
    snapshot->npcs[0].health_current--;
    /* 300% enrage: the enrage is published, but the 0%-calibrated phase is withheld. */
    fixture_put_u64(test_fixture, enrage_node + LAYOUT_VARIABLE_NODE_VALUE_OFFSET, 0x7836012cu);
    encounter_stage(test_fixture->context, snapshot, FIXTURE_PLAYER, FIXTURE_WORLD);
    assert(!snapshot->encounter.phase.valid);
    assert(snapshot->encounter.enrage.valid && snapshot->encounter.enrage.value == 300);
    /* Out-of-range enrage bits are not published. */
    fixture_put_u64(test_fixture, enrage_node + LAYOUT_VARIABLE_NODE_VALUE_OFFSET, 0x78360fffu);
    encounter_stage(test_fixture->context, snapshot, FIXTURE_PLAYER, FIXTURE_WORLD);
    assert(!snapshot->encounter.enrage.valid);
    fixture_destroy(test_fixture);
}

static fixture *tick_fixture(void)
{
    fixture *test_fixture = fixture_create();
    const unsigned char handler_guard[] = {0x48, 0x8b, 0x0d, 0x94, 0xaf, 0x3c, 0x01, 0xff, 0x81,
                                           0xf0, 0xdb, 0x00, 0x00, 0xe8, 0xc1, 0x0c, 0x8b, 0x00};
    fixture_add_block(test_fixture, FIXTURE_MODULE_BASE + TICK_HANDLER_GUARD_RVA,
                      sizeof handler_guard);
    memcpy(fixture_bytes(test_fixture, FIXTURE_MODULE_BASE + TICK_HANDLER_GUARD_RVA,
                         sizeof handler_guard),
           handler_guard, sizeof handler_guard);
    fixture_add_block(test_fixture, FIXTURE_MODULE_BASE + TICK_OWNER_GLOBAL_RVA, 8);
    fixture_add_block(test_fixture, TICK_OWNER, TICK_COUNTER_OFFSET + 4);
    fixture_put_u64(test_fixture, FIXTURE_MODULE_BASE + TICK_OWNER_GLOBAL_RVA, TICK_OWNER);
    test_fixture->snapshot->combat.scene_state = LAYOUT_IN_GAME_STATE;
    return test_fixture;
}

static void sample_tick(fixture *test_fixture, uint32_t counter)
{
    fixture_put_u32(test_fixture, TICK_OWNER + TICK_COUNTER_OFFSET, counter);
    test_fixture->snapshot->info.sequence++;
    encounter_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_PLAYER, FIXTURE_WORLD);
    encounter_commit(test_fixture->context, test_fixture->snapshot);
}

static void publish_tick_baseline(fixture *test_fixture)
{
    /* Model the normal frame publisher; direct decoder fixtures do not publish themselves. */
    memcpy(test_fixture->context->latest_frame, test_fixture->snapshot,
           sizeof *test_fixture->snapshot);
}

/** Replay the form, pose and tick evidence at the 300% practice opening. */
static fixture *opening_fixture(void)
{
    fixture *sample = fixture_create();
    rs3_snapshot *frame = sample->snapshot;
    sample->context->target.pid = 14;
    sample->context->target.process_creation_time = 55;
    frame->info.sequence = 2821;
    frame->info.monotonic_ns = 88975287700ull;
    frame->combat.scene_epoch = 9;
    frame->encounter.game_tick = (rs3_game_tick){.counter = 507, .valid = 1};
    frame->encounter.raw_count = 1;
    frame->encounter.raw[0] = (rs3_encounter_raw){.value = 2035482924, .varp_id = 6359, .valid = 1};
    frame->encounter.stage_raw.valid = 1;
    frame->info.npc_count = frame->spatial.npc_count = 1;
    frame->npcs[0] = (rs3_npc){.instance_id = 1,
                               .runtime_id = 62,
                               .config_id = 22892,
                               .flags = RS3_NPC_CONFIG | RS3_NPC_HEALTH,
                               .health_current = 1,
                               .health_max = 1};
    frame->npc_animations[0] = (rs3_npc_animation){.instance_id = 1,
                                                   .runtime_id = 62,
                                                   .config_id = 22892,
                                                   .action_sequence = 28962,
                                                   .valid = 1};
    frame->spatial.player =
        (rs3_actor_spatial){.instance_id = 1,
                            .runtime_id = 306,
                            .valid_mask = RS3_SPATIAL_TILE | RS3_SPATIAL_SAME_WORLD,
                            .tile = {.valid = 1}};
    frame->npc_spatial[0] = frame->spatial.player;
    frame->npc_spatial[0].runtime_id = 62;
    encounter_commit(sample->context, frame);
    publish_tick_baseline(sample);
    frame->info.sequence++;
    frame->info.monotonic_ns = 89005287700ull;
    frame->encounter.game_tick.counter = 508;
    frame->npcs[0].config_id = frame->npc_animations[0].config_id = 22891;
    frame->npcs[0].health_current = frame->npcs[0].health_max = 600000;
    frame->npc_spatial[0].valid_mask |= RS3_SPATIAL_TARGET;
    frame->npc_spatial[0].target_kind = RS3_SPATIAL_TARGET_PLAYER;
    frame->npc_spatial[0].target_runtime_id = 306;
    return sample;
}

static void activation_preserves_the_native_source_frame_until_tick_change(void)
{
    fixture *sample = opening_fixture();
    rs3_snapshot *frame = sample->snapshot;
    rs3_telos_activation result;
    assert(rs3_encounter_sizeof(RS3_ENCOUNTER_SIZE_TELOS_ACTIVATION) == sizeof result);
    assert(rs3_snapshot_telos_activation(NULL, &result, sizeof result) == RS3_E_ARGUMENT);
    assert(rs3_snapshot_telos_activation(frame, &result, 1) == RS3_E_ABI);
    for (uint32_t index = 0; index < 5; index++)
    {
        encounter_commit(sample->context, frame);
        assert(rs3_snapshot_telos_activation(frame, &result, sizeof result) == RS3_OK);
        assert(result.valid && !result.reason && result.sample_sequence == 2822);
        assert(result.observed_ns == 89005287700ull && result.game_tick == 508);
        assert(result.instance_id == 1 && result.runtime_id == 62);
        assert(result.player_instance_id == 1 && result.player_index == 306);
        publish_tick_baseline(sample);
        frame->info.sequence++;
        frame->info.monotonic_ns += 50000000;
    }
    frame->encounter.game_tick.counter++;
    encounter_commit(sample->context, frame);
    assert(!frame->telos_activation.valid && !frame->telos_activation.observed_ns);
    encounter_clear(frame);
    assert(!frame->telos_activation.valid &&
           frame->telos_activation.reason == RS3_ENCOUNTER_UNMAPPED);
    fixture_destroy(sample);
}

static void activation_rejects_gaps_and_ambiguous_evidence(void)
{
    fixture *sample = opening_fixture();
    rs3_snapshot *frame = sample->snapshot;
    rs3_snapshot *prior = sample->context->latest_frame;
#define REJECT_CHANGED(field, value)                                                               \
    do                                                                                             \
    {                                                                                              \
        uint64_t saved = (field);                                                                  \
        (field) = (value);                                                                         \
        encounter_commit(sample->context, frame);                                                  \
        assert(!frame->telos_activation.valid);                                                    \
        (field) = saved;                                                                           \
    } while (0)
    REJECT_CHANGED(prior->encounter.pid, 2);
    REJECT_CHANGED(prior->encounter.process_creation_time, 3);
    REJECT_CHANGED(prior->encounter.scene_epoch, 7);
    REJECT_CHANGED(prior->encounter.sample_sequence, 2800);
    REJECT_CHANGED(prior->encounter.observed_ns, frame->info.monotonic_ns - 150000001);
    REJECT_CHANGED(prior->encounter.game_tick.counter, 506);
    REJECT_CHANGED(prior->npc_animations[0].action_sequence, 28929);
    REJECT_CHANGED(prior->encounter.raw[0].value, 300);
    REJECT_CHANGED(prior->spatial.player.instance_id, 2);
    REJECT_CHANGED(frame->encounter.game_tick.valid, 0);
    REJECT_CHANGED(frame->encounter.stage_raw.value, 1);
    REJECT_CHANGED(frame->info.skipped_npcs, 1);
    REJECT_CHANGED(frame->npc_spatial[0].target_runtime_id, 307);
    REJECT_CHANGED(frame->npc_spatial[0].target_kind, RS3_SPATIAL_TARGET_NPC);
    REJECT_CHANGED(frame->npc_spatial[0].tile.plane, 1);
    REJECT_CHANGED(frame->npcs[0].health_current, 0);
    frame->npcs[1] = prior->npcs[0];
    REJECT_CHANGED(frame->info.npc_count, 2);
#undef REJECT_CHANGED
    encounter_commit(sample->context, frame);
    assert(frame->telos_activation.valid);
    frame->npc_spatial[0].target_runtime_id = 307;
    encounter_commit(sample->context, frame);
    publish_tick_baseline(sample);
    frame->info.sequence++;
    frame->info.monotonic_ns += 50000000;
    frame->npc_spatial[0].target_runtime_id = 306;
    encounter_commit(sample->context, frame);
    assert(!frame->telos_activation.valid);
    fixture_destroy(sample);
}

static void received_counter_is_independent_of_client_clock_and_telos(void)
{
    fixture *test_fixture = tick_fixture();
    sample_tick(test_fixture, 100);
    assert(!test_fixture->snapshot->encounter.game_tick.valid);
    assert(test_fixture->snapshot->encounter.game_tick.reason == RS3_ENCOUNTER_TICK_BASELINE);
    publish_tick_baseline(test_fixture);
    test_fixture->snapshot->info.logic_tick = UINT32_MAX;
    sample_tick(test_fixture, 101);
    const rs3_game_tick *tick = &test_fixture->snapshot->encounter.game_tick;
    assert(tick->valid && tick->counter == 101 && !tick->reason);
    assert(isnan(tick->phase_ms) && isnan(tick->uncertainty_ms));
    assert(!test_fixture->snapshot->encounter.phase.valid);
    uint64_t changed_ns = test_fixture->snapshot->encounter_tick_last_change_ns;
    publish_tick_baseline(test_fixture);
    test_fixture->snapshot->info.logic_tick = 3;
    sample_tick(test_fixture, 101);
    assert(tick->valid && tick->counter == 101);
    assert(test_fixture->snapshot->encounter_tick_last_change_ns == changed_ns);
    fixture_destroy(test_fixture);
}

static void compatibility_received_counter_requires_its_own_handler(void)
{
    fixture *test_fixture = fixture_create_for_profile(&profile_compatibility);
    const uint64_t handler = FIXTURE_MODULE_BASE + 0x36952du;
    const uint64_t owner_global = FIXTURE_MODULE_BASE + 0x16d15e8u;
    const unsigned char guard[] = {0x48, 0x8b, 0x0d, 0xb4, 0x80, 0x36, 0x01, 0xff, 0x81,
                                   0xf0, 0xdb, 0x00, 0x00, 0xe8, 0x91, 0x0b, 0x8b, 0x00};
    fixture_add_block(test_fixture, handler, sizeof guard);
    fixture_add_block(test_fixture, owner_global, sizeof(uint64_t));
    fixture_add_block(test_fixture, TICK_OWNER, TICK_COUNTER_OFFSET + sizeof(uint32_t));
    memcpy(fixture_bytes(test_fixture, handler, sizeof guard), guard, sizeof guard);
    fixture_put_u64(test_fixture, owner_global, TICK_OWNER);
    test_fixture->snapshot->combat.scene_state = LAYOUT_IN_GAME_STATE;
    sample_tick(test_fixture, 100);
    publish_tick_baseline(test_fixture);
    sample_tick(test_fixture, 101);
    assert(test_fixture->snapshot->encounter.game_tick.valid);
    assert(test_fixture->snapshot->encounter.game_tick.counter == 101);
    assert(isnan(test_fixture->snapshot->encounter.game_tick.phase_ms));
    *fixture_bytes(test_fixture, handler, 1) ^= 1;
    publish_tick_baseline(test_fixture);
    sample_tick(test_fixture, 102);
    assert(!test_fixture->snapshot->encounter.game_tick.valid);
    fixture_destroy(test_fixture);
}

static void tick_rejects_torn_owner_counter_and_instruction_guard(void)
{
    fixture *test_fixture = tick_fixture();
    fixture_mutate_on_read(test_fixture, FIXTURE_MODULE_BASE + TICK_OWNER_GLOBAL_RVA, 2,
                           FIXTURE_MODULE_BASE + TICK_OWNER_GLOBAL_RVA, 0);
    sample_tick(test_fixture, 100);
    assert(!test_fixture->snapshot->encounter.game_tick.valid);
    assert(test_fixture->snapshot->encounter.game_tick.reason == RS3_READ_FAILED);
    fixture_clear_mutation(test_fixture);
    fixture_put_u64(test_fixture, FIXTURE_MODULE_BASE + TICK_OWNER_GLOBAL_RVA, TICK_OWNER);
    fixture_mutate_on_read(test_fixture, TICK_OWNER + TICK_COUNTER_OFFSET, 2,
                           TICK_OWNER + TICK_COUNTER_OFFSET, 101);
    sample_tick(test_fixture, 100);
    assert(test_fixture->snapshot->encounter.game_tick.reason == RS3_READ_FAILED);
    fixture_clear_mutation(test_fixture);
    fixture_bytes(test_fixture, FIXTURE_MODULE_BASE + TICK_HANDLER_GUARD_RVA, 1)[0] = 0;
    sample_tick(test_fixture, 102);
    assert(!test_fixture->snapshot->encounter.game_tick.valid);
    assert(test_fixture->snapshot->encounter_tick_owner == 0);
    fixture_destroy(test_fixture);
}

static void tick_stall_reset_and_identity_changes_drop_validity(void)
{
    fixture *test_fixture = tick_fixture();
    sample_tick(test_fixture, 100);
    publish_tick_baseline(test_fixture);
    sample_tick(test_fixture, 101);
    publish_tick_baseline(test_fixture);
    test_fixture->context->latest_frame->encounter_tick_last_change_ns -= STALE_TICK_AGE_NS;
    sample_tick(test_fixture, 101);
    assert(!test_fixture->snapshot->encounter.game_tick.valid);
    assert(test_fixture->snapshot->encounter.game_tick.reason == RS3_ENCOUNTER_TICK_STALLED);
    publish_tick_baseline(test_fixture);
    sample_tick(test_fixture, 1);
    assert(test_fixture->snapshot->encounter.game_tick.reason == RS3_ENCOUNTER_TICK_RESET);
    publish_tick_baseline(test_fixture);
    test_fixture->context->target.process_creation_time++;
    sample_tick(test_fixture, 2);
    assert(test_fixture->snapshot->encounter.game_tick.reason == RS3_ENCOUNTER_TICK_BASELINE);
    assert(!test_fixture->snapshot->encounter.game_tick.valid);
    publish_tick_baseline(test_fixture);
    test_fixture->snapshot->info.sequence++;
    sample_tick(test_fixture, 3);
    assert(test_fixture->snapshot->encounter.game_tick.reason == RS3_ENCOUNTER_TICK_BASELINE);
    fixture_destroy(test_fixture);
}

static void tick_wraps_without_regressing_and_clear_removes_baseline(void)
{
    fixture *test_fixture = tick_fixture();
    sample_tick(test_fixture, UINT32_MAX - 1);
    publish_tick_baseline(test_fixture);
    sample_tick(test_fixture, UINT32_MAX);
    assert(test_fixture->snapshot->encounter.game_tick.valid);
    publish_tick_baseline(test_fixture);
    sample_tick(test_fixture, 0);
    assert(test_fixture->snapshot->encounter.game_tick.valid);
    assert(test_fixture->snapshot->encounter.game_tick.counter == (uint64_t)UINT32_MAX + 1);
    encounter_clear(test_fixture->snapshot);
    assert(!test_fixture->snapshot->encounter.game_tick.valid);
    assert(!test_fixture->snapshot->encounter_tick_owner);
    assert(!test_fixture->snapshot->encounter_tick_counter);
    assert(!test_fixture->snapshot->encounter_tick_last_change_ns);
    assert(!test_fixture->snapshot->encounter_tick_primed);
    assert(isnan(test_fixture->snapshot->encounter.game_tick.phase_ms));
    fixture_destroy(test_fixture);
}

static void compatibility_cleanse_requires_a_scoped_exact_system_message(void)
{
    const uint64_t getter = FIXTURE_MODULE_BASE + 0x350f49u;
    const uint64_t manager = 0x9a0000, buckets = 0x9a1000, node = 0x9a2000, text = 0x9a3000;
    const uint32_t message_id = 10, logic_tick = 12345, bucket_count = 16;
    const unsigned char guard[] = {0x48, 0x8b, 0x98, 0x88, 0x98, 1, 0};
    const char line[] = "<col=EB2F2F>The anima stream cleanses you.";
    fixture *sample = fixture_create_for_profile(&profile_compatibility);
    rs3_snapshot *snapshot = sample->snapshot;
    fixture_add_block(sample, getter, sizeof guard);
    fixture_add_block(sample, manager, 0x8cc);
    fixture_add_block(sample, buckets, (bucket_count + 1) * sizeof(uint64_t));
    fixture_add_block(sample, node, 0xc0);
    fixture_add_block(sample, text, sizeof line);
    memcpy(fixture_bytes(sample, getter, sizeof guard), guard, sizeof guard);
    memcpy(fixture_bytes(sample, text, sizeof line), line, sizeof line);
    fixture_put_u64(sample, FIXTURE_WORLD + 0x19888, manager);
    fixture_put_u64(sample, manager, FIXTURE_MODULE_BASE + 0x150d828);
    fixture_put_u32(sample, manager + 0x18, message_id + 1);
    fixture_put_u64(sample, manager + 0x8c0, buckets);
    fixture_put_u32(sample, manager + 0x8c8, bucket_count);
    fixture_put_u64(sample, buckets + bucket_count * sizeof(uint64_t), UINT64_MAX);
    fixture_put_u64(sample, buckets + (message_id + 1) * sizeof(uint64_t), UINT64_MAX);
    fixture_put_u64(sample, buckets + message_id * sizeof(uint64_t), node);
    fixture_put_u32(sample, node, message_id);
    fixture_put_u32(sample, node + 0x10, message_id);
    fixture_put_u32(sample, node + 0x14, logic_tick);
    fixture_put_u64(sample, node + 0x90, text);
    fixture_put_u64(sample, node + 0x98, sizeof line - 1);
    fixture_bytes(sample, node + 0xa7, 1)[0] = 0x80;

    encounter_clear(snapshot);
    snapshot->info.npc_count = 1;
    snapshot->npcs[0].config_id = 22891;
    snapshot->npcs[0].flags = RS3_NPC_CONFIG;
    snapshot->encounter.raw_count = 1;
    snapshot->encounter.raw[0] =
        (rs3_encounter_raw){.varp_id = 6359, .valid = 1, .value = 1u << 29};
    snapshot->encounter.stage_raw.valid = 1;
    encounter_stage_cleanse(sample->context, snapshot, FIXTURE_WORLD);
    assert(!snapshot->telos_cleanse.valid);
    snapshot->encounter.stage_raw.value = 1;
    encounter_stage_cleanse(sample->context, snapshot, FIXTURE_WORLD);
    rs3_telos_cleanse result;
    assert(rs3_snapshot_telos_cleanse(snapshot, &result, sizeof result) == RS3_OK);
    assert(result.valid && result.message_id == message_id &&
           result.client_logic_tick == logic_tick);
    assert(rs3_snapshot_telos_cleanse(snapshot, &result, 1) == RS3_E_ABI);
    assert(rs3_encounter_sizeof(RS3_ENCOUNTER_SIZE_TELOS_CLEANSE) == sizeof result);

    fixture_put_u32(sample, node + 0x20, 1);
    fixture_put_u32(sample, manager + 0x18, message_id + 2);
    encounter_stage_cleanse(sample->context, snapshot, FIXTURE_WORLD);
    assert(!snapshot->telos_cleanse.valid && snapshot->telos_cleanse.reason == RS3_NOT_SET);
    fixture_destroy(sample);
}

int main(void)
{
    RUN_TEST(auto_retaliate_requires_the_pinned_profile_and_stable_boolean);
    RUN_TEST(present_stage_is_not_a_phase_or_game_tick);
    RUN_TEST(absence_and_zero_are_distinct);
    RUN_TEST(changed_table_invalidates_raw_fields);
    RUN_TEST(snapshot_accessor_and_commit_preserve_provenance);
    RUN_TEST(labelled_phases_and_enrage_require_active_telos);
    RUN_TEST(compatibility_phase_requires_zero_enrage_and_matching_hp);
    RUN_TEST(activation_preserves_the_native_source_frame_until_tick_change);
    RUN_TEST(activation_rejects_gaps_and_ambiguous_evidence);
    RUN_TEST(received_counter_is_independent_of_client_clock_and_telos);
    RUN_TEST(compatibility_received_counter_requires_its_own_handler);
    RUN_TEST(tick_rejects_torn_owner_counter_and_instruction_guard);
    RUN_TEST(tick_stall_reset_and_identity_changes_drop_validity);
    RUN_TEST(tick_wraps_without_regressing_and_clear_removes_baseline);
    RUN_TEST(compatibility_cleanse_requires_a_scoped_exact_system_message);
    return 0;
}
