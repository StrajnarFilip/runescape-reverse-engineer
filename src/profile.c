/* Exact build-specific instruction guards. No signature scanning occurs at runtime. */
#include "profile.h"

#include <string.h>

#include "memory.h"

int profile_uses_primary_layout(const client_profile *profile)
{
    return profile == &profile_primary || profile_has_independent_guards(profile);
}

int profile_has_independent_guards(const client_profile *profile)
{
    return profile == &profile_updated || profile == &profile_952_4 || profile == &profile_952_5;
}

uint32_t profile_resolve_rva(const client_profile *profile, uint32_t original_rva)
{
    if (profile == NULL)
    {
        return 0;
    }
    if (!profile_has_independent_guards(profile))
    {
        return original_rva;
    }
    for (size_t index = 0; index < profile->rva_relocation_count; index++)
    {
        if (profile->rva_relocations[index].previous == original_rva)
        {
            return profile->rva_relocations[index].current;
        }
    }
    for (size_t index = 0; index < profile->code_override_count; index++)
    {
        if (profile->code_overrides[index].previous.rva == original_rva)
        {
            return profile->code_overrides[index].current.rva;
        }
    }
    return 0;
}

int profile_code_matches(rs3_context *context, uint32_t original_rva,
                         const unsigned char *original_bytes, size_t length)
{
    unsigned char observed[sizeof((profile_signature *)0)->bytes];
    if (context == NULL || context->target.profile == NULL || original_bytes == NULL ||
        length == 0 || length > sizeof observed)
    {
        return 0;
    }
    uint32_t rva = original_rva;
    const unsigned char *expected = original_bytes;
    if (profile_has_independent_guards(context->target.profile))
    {
        const profile_code_override *replacement = NULL;
        const client_profile *profile = context->target.profile;
        for (size_t index = 0; index < profile->code_override_count; index++)
        {
            if (profile->code_overrides[index].previous.rva == original_rva)
            {
                replacement = &profile->code_overrides[index];
                break;
            }
        }
        /* The old caller must still describe the exact reviewed field access. */
        if (replacement == NULL || replacement->previous.length != length ||
            memcmp(replacement->previous.bytes, original_bytes, length) != 0 ||
            replacement->current.length == 0 || replacement->current.length > sizeof observed)
        {
            return 0;
        }
        rva = replacement->current.rva;
        expected = replacement->current.bytes;
        length = replacement->current.length;
    }
    return memory_read(context, context->target.module_base + rva, observed, length) &&
           memcmp(observed, expected, length) == 0;
}
