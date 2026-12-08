import re

from django import forms

from .models import Medicine

INPUT_CLASS = (
    'w-full h-9 px-3 text-sm bg-white border border-[#E3E6E3] rounded '
    'text-[#1A201D] placeholder-[#6E7872] focus:outline-none focus:border-[#2A6F68] focus:ring-1 focus:ring-[#2A6F68]'
)


class MedicineForm(forms.ModelForm):
    """Form for authorized administrators to register a new medicine in the master catalog."""

    class Meta:
        model = Medicine
        fields = [
            'medicine_id',
            'medicine_name',
            'generic_name',
            'brand_name',
            'category',
            'dosage_form',
            'strength',
            'unit_of_measure',
            'storage_requirement',
            'essential_medicine_flag',
        ]
        widgets = {
            'medicine_id': forms.TextInput(attrs={'class': INPUT_CLASS, 'placeholder': 'e.g. M041'}),
            'medicine_name': forms.TextInput(attrs={'class': INPUT_CLASS, 'placeholder': 'e.g. Cefixime 200 mg Tablet'}),
            'generic_name': forms.TextInput(attrs={'class': INPUT_CLASS, 'placeholder': 'e.g. Cefixime'}),
            'brand_name': forms.TextInput(attrs={'class': INPUT_CLASS, 'placeholder': 'Optional brand name'}),
            'category': forms.TextInput(attrs={'class': INPUT_CLASS, 'placeholder': 'e.g. Antibiotics'}),
            'dosage_form': forms.TextInput(attrs={'class': INPUT_CLASS, 'placeholder': 'e.g. tablet, capsule, vial'}),
            'strength': forms.TextInput(attrs={'class': INPUT_CLASS, 'placeholder': 'e.g. 200 mg'}),
            'unit_of_measure': forms.TextInput(attrs={'class': INPUT_CLASS, 'placeholder': 'e.g. tablet'}),
            'storage_requirement': forms.TextInput(
                attrs={'class': INPUT_CLASS, 'placeholder': 'e.g. Store below 25°C in a dry place'}
            ),
            'essential_medicine_flag': forms.CheckboxInput(
                attrs={'class': 'h-4 w-4 rounded border-[#E3E6E3] text-[#143D2B] focus:ring-[#2A6F68]'}
            ),
        }

    def clean_medicine_id(self):
        value = self.cleaned_data['medicine_id'].strip().upper()
        if not re.match(r'^M[0-9A-Z_-]{2,15}$', value):
            raise forms.ValidationError('Medicine ID must start with "M" followed by alphanumeric characters (e.g. M041).')
        return value
